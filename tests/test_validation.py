import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from tests.conftest import post_webhook, webhook_payload


async def test_unknown_user_returns_404_and_stores_nothing(
    client: AsyncClient, session: AsyncSession
) -> None:
    response = await post_webhook(client, webhook_payload(user_id=999999))

    assert response.status_code == 404

    payments = (await session.execute(text("SELECT count(*) FROM payments"))).scalar_one()
    assert payments == 0

    result = (await session.execute(text("SELECT result FROM webhook_events"))).scalar_one()
    assert result == "user_not_found"


async def test_same_payment_id_with_different_amount_returns_409(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    await post_webhook(client, webhook_payload(user_id, amount=4900))
    response = await post_webhook(client, webhook_payload(user_id, amount=9900))

    assert response.status_code == 409

    amount = (await session.execute(text("SELECT amount FROM payments"))).scalar_one()
    assert amount == 4900


async def test_same_payment_id_with_different_user_returns_409(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    other_user = (
        await session.execute(
            text("INSERT INTO users (email) VALUES ('other@example.com') RETURNING id")
        )
    ).scalar_one()
    await session.commit()

    await post_webhook(client, webhook_payload(user_id))
    response = await post_webhook(client, webhook_payload(other_user))

    assert response.status_code == 409


async def test_amount_change_during_valid_transition_returns_409(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    await post_webhook(client, webhook_payload(user_id, amount=4900, status="PENDING"))
    response = await post_webhook(
        client, webhook_payload(user_id, amount=999999, status="CONFIRMED")
    )

    assert response.status_code == 409

    amount, status = (await session.execute(text("SELECT amount, status FROM payments"))).one()
    assert amount == 4900
    assert status == "PENDING"

    subscriptions = (await session.execute(text("SELECT count(*) FROM subscriptions"))).scalar_one()
    assert subscriptions == 0


async def test_user_change_during_valid_transition_returns_409(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    other_user = (
        await session.execute(
            text("INSERT INTO users (email) VALUES ('other@example.com') RETURNING id")
        )
    ).scalar_one()
    await session.commit()

    await post_webhook(client, webhook_payload(user_id, status="PENDING"))
    response = await post_webhook(client, webhook_payload(other_user, status="CONFIRMED"))

    assert response.status_code == 409

    stored_user, status = (
        await session.execute(text("SELECT user_id, status FROM payments"))
    ).one()
    assert stored_user == user_id
    assert status == "PENDING"


async def test_missing_signature_returns_401(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    response = await post_webhook(client, webhook_payload(user_id), sign=False)

    assert response.status_code == 401

    payments = (await session.execute(text("SELECT count(*) FROM payments"))).scalar_one()
    assert payments == 0

    signature_valid, result = (
        await session.execute(text("SELECT signature_valid, result FROM webhook_events"))
    ).one()
    assert signature_valid is False
    assert result == "unauthorized"


async def test_wrong_signature_returns_401(client: AsyncClient, user_id: int) -> None:
    response = await post_webhook(client, webhook_payload(user_id), secret="wrong-secret")
    assert response.status_code == 401


async def test_previous_secret_is_accepted_during_rotation(
    client: AsyncClient, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ротация не должна ронять вебхуки в зазор между сменой секрета у нас и у банка."""
    settings = get_settings()
    monkeypatch.setattr(settings, "webhook_secret", "new-secret")
    monkeypatch.setattr(settings, "webhook_secret_previous", "test-secret")

    with_new = await post_webhook(
        client, webhook_payload(user_id, payment_id="p-new"), secret="new-secret"
    )
    with_old = await post_webhook(
        client, webhook_payload(user_id, payment_id="p-old"), secret="test-secret"
    )
    with_other = await post_webhook(
        client, webhook_payload(user_id, payment_id="p-bad"), secret="retired"
    )

    assert with_new.status_code == 200
    assert with_old.status_code == 200
    assert with_other.status_code == 401


async def test_tampered_body_returns_401(client: AsyncClient, user_id: int) -> None:
    from app.core.security import compute_signature

    signature = compute_signature(b'{"payment_id":"abc-123"}', "test-secret")
    response = await client.post(
        "/webhook/payment",
        content=b'{"payment_id":"abc-123","user_id":1,"amount":4900,"status":"CONFIRMED"}',
        headers={"Content-Type": "application/json", "X-Signature": signature},
    )
    assert response.status_code == 401


async def test_invalid_payload_returns_422(client: AsyncClient, session: AsyncSession) -> None:
    response = await post_webhook(client, {"payment_id": "abc-123", "amount": -1})

    assert response.status_code == 422

    result = (await session.execute(text("SELECT result FROM webhook_events"))).scalar_one()
    assert result == "invalid_payload"


async def test_malformed_json_is_recorded(client: AsyncClient, session: AsyncSession) -> None:
    response = await post_webhook(client, "{not json")

    assert response.status_code == 422

    payload = (await session.execute(text("SELECT payload FROM webhook_events"))).scalar_one()
    assert "__raw__" in payload


# Вход, который не может быть принят никогда, обязан давать 4xx, а не 5xx:
# 5xx означает для банка «повтори», и он будет ретраить бесконечно.


async def test_oversized_payment_id_returns_422_and_is_recorded(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    response = await post_webhook(client, webhook_payload(user_id, payment_id="x" * 200))

    assert response.status_code == 422

    # Журнал не должен падать на значении длиннее колонки: обрезаем ключ поиска,
    # полное значение остаётся в payload.
    stored_key, payload = (
        await session.execute(text("SELECT payment_id, payload FROM webhook_events"))
    ).one()
    assert len(stored_key) == 128
    assert payload["payment_id"] == "x" * 200


async def test_amount_above_bigint_returns_422(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    response = await post_webhook(client, webhook_payload(user_id, amount=10**25))

    assert response.status_code == 422

    payments = (await session.execute(text("SELECT count(*) FROM payments"))).scalar_one()
    assert payments == 0


async def test_user_id_above_bigint_returns_422(client: AsyncClient) -> None:
    response = await post_webhook(client, webhook_payload(user_id=10**25))
    assert response.status_code == 422


async def test_null_byte_in_payment_id_returns_422(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    response = await post_webhook(client, webhook_payload(user_id, payment_id="abc\x00def"))

    assert response.status_code == 422

    result = (await session.execute(text("SELECT result FROM webhook_events"))).scalar_one()
    assert result == "invalid_payload"


async def test_deeply_nested_payload_returns_422(
    client: AsyncClient, session: AsyncSession
) -> None:
    payload: dict[str, object] = {"payment_id": "deep", "user_id": 1, "amount": 1}
    node = payload
    for _ in range(3000):
        child: dict[str, object] = {}
        node["n"] = child
        node = child

    response = await post_webhook(client, payload)

    assert response.status_code == 422

    stored = (await session.execute(text("SELECT payload FROM webhook_events"))).scalar_one()
    assert "__raw__" in stored


async def test_deeply_nested_array_body_returns_422(
    client: AsyncClient, session: AsyncSession
) -> None:
    """Массив проверяется тем же лимитом, что и объект: журнал обходит и его."""
    response = await post_webhook(client, "[" * 100 + "1" + "]" * 100)

    assert response.status_code == 422

    stored = (await session.execute(text("SELECT payload FROM webhook_events"))).scalar_one()
    assert "__raw__" in stored


async def test_unparsable_body_is_truncated_in_audit(
    client: AsyncClient, session: AsyncSession
) -> None:
    response = await post_webhook(client, "{" + "x" * 50000)

    assert response.status_code == 422

    stored = (await session.execute(text("SELECT payload FROM webhook_events"))).scalar_one()
    assert len(stored["__raw__"]) == 8192


async def test_lone_surrogate_in_payment_id_returns_422(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    response = await post_webhook(client, webhook_payload(user_id, payment_id="a\ud800b"))

    assert response.status_code == 422

    result = (await session.execute(text("SELECT result FROM webhook_events"))).scalar_one()
    assert result == "invalid_payload"


async def test_lone_surrogate_in_ignored_field_does_not_break_audit(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    payload = webhook_payload(user_id)
    payload["note"] = "a\ud800b"

    response = await post_webhook(client, payload)

    assert response.status_code == 200

    stored = (await session.execute(text("SELECT payload FROM webhook_events"))).scalar_one()
    assert stored["note"] == "ab"


async def test_null_byte_in_ignored_field_does_not_break_audit(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    payload = webhook_payload(user_id)
    payload["note"] = "a\x00b"

    response = await post_webhook(client, payload)

    assert response.status_code == 200

    stored = (await session.execute(text("SELECT payload FROM webhook_events"))).scalar_one()
    assert stored["note"] == "ab"


@pytest.mark.parametrize("field", ["amount", "user_id"])
async def test_boolean_number_returns_422(
    client: AsyncClient, session: AsyncSession, user_id: int, field: str
) -> None:
    """bool — подтип int: без явного запрета true прошёл бы как 1, то есть сумма
    1 вместо 4900 либо подписка чужому пользователю."""
    payload = webhook_payload(user_id)
    payload[field] = True

    response = await post_webhook(client, payload)

    assert response.status_code == 422

    payments = (await session.execute(text("SELECT count(*) FROM payments"))).scalar_one()
    assert payments == 0


async def test_blank_payment_id_returns_422(client: AsyncClient, user_id: int) -> None:
    response = await post_webhook(client, webhook_payload(user_id, payment_id="   "))

    assert response.status_code == 422


async def test_oversized_body_returns_413_without_storing_it(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    payload = webhook_payload(user_id)
    payload["junk"] = "A" * (64 * 1024)

    response = await post_webhook(client, payload)

    assert response.status_code == 413

    payments = (await session.execute(text("SELECT count(*) FROM payments"))).scalar_one()
    assert payments == 0

    event = (await session.execute(text("SELECT result, payload FROM webhook_events"))).one()
    assert event.result == "too_large"
    # Тело в журнал не попадает: иначе анонимный флуд писал бы в базу сколько пришлёт.
    assert event.payload["__oversized__"] is True
    assert "junk" not in event.payload
