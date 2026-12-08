import asyncio
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import post_webhook, webhook_payload


async def test_confirmed_creates_payment_and_activates_subscription(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    response = await post_webhook(client, webhook_payload(user_id))

    assert response.status_code == 200
    body = response.json()
    assert body["result"] == "processed"
    assert body["subscription_status"] == "active"

    expires_at = datetime.fromisoformat(body["subscription_expires_at"])
    expected = datetime.now(timezone.utc) + timedelta(days=30)
    assert abs((expires_at - expected).total_seconds()) < 60

    payments = (await session.execute(text("SELECT user_id, amount, status FROM payments"))).all()
    assert [tuple(row) for row in payments] == [(user_id, 4900, "CONFIRMED")]


async def test_triple_delivery_creates_single_payment(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    payload = webhook_payload(user_id)

    first = await post_webhook(client, payload)
    second = await post_webhook(client, payload)
    third = await post_webhook(client, payload)

    assert [r.status_code for r in (first, second, third)] == [200, 200, 200]
    assert [r.json()["result"] for r in (first, second, third)] == [
        "processed",
        "duplicate",
        "duplicate",
    ]

    payments = (await session.execute(text("SELECT count(*) FROM payments"))).scalar_one()
    assert payments == 1

    expires_at = (await session.execute(text("SELECT expires_at FROM subscriptions"))).scalar_one()
    assert expires_at == datetime.fromisoformat(first.json()["subscription_expires_at"])

    # Дубли в журнале не схлопываются намеренно.
    events = (await session.execute(text("SELECT count(*) FROM webhook_events"))).scalar_one()
    assert events == 3


async def test_concurrent_duplicates_create_single_payment(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    payload = webhook_payload(user_id)

    responses = await asyncio.gather(*(post_webhook(client, payload) for _ in range(10)))

    assert {r.status_code for r in responses} == {200}
    results = [r.json()["result"] for r in responses]
    assert results.count("processed") == 1
    assert results.count("duplicate") == 9

    payments = (await session.execute(text("SELECT count(*) FROM payments"))).scalar_one()
    assert payments == 1

    subscriptions = (await session.execute(text("SELECT count(*) FROM subscriptions"))).scalar_one()
    assert subscriptions == 1


async def test_concurrent_distinct_payments_extend_subscription_twice(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    """Два разных платежа одного пользователя одновременно должны дать ровно +60 дней.

    Здесь проверяется не идемпотентность, а отсутствие потерянного обновления:
    если бы срок считался в Python, вторая транзакция перезаписала бы первую.
    """
    responses = await asyncio.gather(
        *(post_webhook(client, webhook_payload(user_id, payment_id=f"pay-{i}")) for i in range(2))
    )

    assert {r.status_code for r in responses} == {200}

    expires_at = (await session.execute(text("SELECT expires_at FROM subscriptions"))).scalar_one()
    expected = datetime.now(timezone.utc) + timedelta(days=60)
    assert abs((expires_at - expected).total_seconds()) < 60

    payments = (await session.execute(text("SELECT count(*) FROM payments"))).scalar_one()
    assert payments == 2


async def test_distinct_payments_extend_subscription_cumulatively(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    first = await post_webhook(client, webhook_payload(user_id, payment_id="pay-1"))
    second = await post_webhook(client, webhook_payload(user_id, payment_id="pay-2"))

    first_expires = datetime.fromisoformat(first.json()["subscription_expires_at"])
    second_expires = datetime.fromisoformat(second.json()["subscription_expires_at"])

    assert second_expires - first_expires == timedelta(days=30)

    payments = (await session.execute(text("SELECT count(*) FROM payments"))).scalar_one()
    assert payments == 2
