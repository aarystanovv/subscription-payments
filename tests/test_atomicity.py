import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.subscription import SubscriptionRepository
from tests.conftest import post_webhook, webhook_payload


@pytest.fixture
def broken_activation(monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("process killed between payment insert and subscription upsert")

    monkeypatch.setattr(SubscriptionRepository, "activate", boom)


async def test_failure_after_payment_insert_leaves_no_payment(
    client: AsyncClient, session: AsyncSession, user_id: int, broken_activation: None
) -> None:
    response = await post_webhook(client, webhook_payload(user_id))

    assert response.status_code == 500

    payments = (await session.execute(text("SELECT count(*) FROM payments"))).scalar_one()
    subscriptions = (await session.execute(text("SELECT count(*) FROM subscriptions"))).scalar_one()

    assert payments == 0
    assert subscriptions == 0

    # Журнал живёт вне бизнес-транзакции и переживает откат.
    event = (await session.execute(text("SELECT result, error FROM webhook_events"))).one()
    assert event.result == "error"
    assert "process killed" in event.error


async def test_bank_retry_after_failure_succeeds(
    client: AsyncClient,
    session: AsyncSession,
    user_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = SubscriptionRepository.activate
    calls = {"n": 0}

    async def flaky(self: SubscriptionRepository, *args: object, **kwargs: object) -> object:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("transient failure")
        return await original(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(SubscriptionRepository, "activate", flaky)

    payload = webhook_payload(user_id)
    failed = await post_webhook(client, payload)
    retried = await post_webhook(client, payload)

    assert failed.status_code == 500
    assert retried.status_code == 200
    assert retried.json()["result"] == "processed"

    payments = (await session.execute(text("SELECT count(*) FROM payments"))).scalar_one()
    assert payments == 1
