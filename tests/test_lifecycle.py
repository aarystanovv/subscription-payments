from datetime import datetime, timezone

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import post_webhook, webhook_payload


async def test_pending_records_payment_without_subscription(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    response = await post_webhook(client, webhook_payload(user_id, status="PENDING"))

    assert response.status_code == 200
    assert response.json()["result"] == "recorded"

    subscriptions = (await session.execute(text("SELECT count(*) FROM subscriptions"))).scalar_one()
    assert subscriptions == 0


async def test_rejected_does_not_activate(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    response = await post_webhook(client, webhook_payload(user_id, status="REJECTED"))

    assert response.json()["result"] == "recorded"
    subscriptions = (await session.execute(text("SELECT count(*) FROM subscriptions"))).scalar_one()
    assert subscriptions == 0


async def test_pending_then_confirmed_activates_once(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    await post_webhook(client, webhook_payload(user_id, status="PENDING"))
    confirmed = await post_webhook(client, webhook_payload(user_id, status="CONFIRMED"))
    repeated = await post_webhook(client, webhook_payload(user_id, status="CONFIRMED"))

    assert confirmed.json()["result"] == "processed"
    assert repeated.json()["result"] == "duplicate"

    stored = (await session.execute(text("SELECT expires_at FROM subscriptions"))).scalar_one()
    assert datetime.fromisoformat(confirmed.json()["subscription_expires_at"]) == stored

    payments = (await session.execute(text("SELECT count(*) FROM payments"))).scalar_one()
    assert payments == 1


async def test_refund_revokes_subscription(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    await post_webhook(client, webhook_payload(user_id, status="CONFIRMED"))
    refund = await post_webhook(client, webhook_payload(user_id, status="REFUNDED"))

    assert refund.status_code == 200
    assert refund.json()["result"] == "processed"
    assert refund.json()["subscription_status"] == "cancelled"

    status, expires_at = (
        await session.execute(text("SELECT status, expires_at FROM subscriptions"))
    ).one()
    assert status == "cancelled"
    assert expires_at <= datetime.now(timezone.utc)


async def test_confirmed_after_refund_does_not_restore_access(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    """Запоздавший ретрай CONFIRMED после возврата не должен вернуть доступ."""
    await post_webhook(client, webhook_payload(user_id, status="CONFIRMED"))
    await post_webhook(client, webhook_payload(user_id, status="REFUNDED"))

    late_retry = await post_webhook(client, webhook_payload(user_id, status="CONFIRMED"))

    assert late_retry.status_code == 200
    assert late_retry.json()["result"] == "ignored"

    status, expires_at = (
        await session.execute(text("SELECT status, expires_at FROM subscriptions"))
    ).one()
    assert status == "cancelled"
    assert expires_at <= datetime.now(timezone.utc)

    payment_status = (await session.execute(text("SELECT status FROM payments"))).scalar_one()
    assert payment_status == "REFUNDED"


async def test_refund_of_unseen_payment_is_recorded_and_revokes(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    """Возврат по платежу, CONFIRMED которого мы не видели: пропуск доставки —
    не повод игнорировать возврат, поэтому платёж заводится и доступ снимается."""
    await post_webhook(client, webhook_payload(user_id, payment_id="seen"))
    response = await post_webhook(
        client, webhook_payload(user_id, payment_id="never-seen", status="REFUNDED")
    )

    assert response.status_code == 200
    assert response.json()["subscription_status"] == "cancelled"

    rows = (
        await session.execute(text("SELECT payment_id, status FROM payments ORDER BY payment_id"))
    ).all()
    assert [tuple(row) for row in rows] == [("never-seen", "REFUNDED"), ("seen", "CONFIRMED")]


async def test_backward_transition_is_ignored(
    client: AsyncClient, session: AsyncSession, user_id: int
) -> None:
    await post_webhook(client, webhook_payload(user_id, status="CONFIRMED"))
    stale = await post_webhook(client, webhook_payload(user_id, status="PENDING"))

    assert stale.status_code == 200
    assert stale.json()["result"] == "ignored"

    status = (await session.execute(text("SELECT status FROM payments"))).scalar_one()
    assert status == "CONFIRMED"

    subscription_status = (
        await session.execute(text("SELECT status FROM subscriptions"))
    ).scalar_one()
    assert subscription_status == "active"
