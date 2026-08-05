import asyncio
import json
import os
import subprocess
from collections.abc import AsyncGenerator, Iterator
from pathlib import Path
from typing import Any

os.environ["DB_NAME"] = os.getenv("TEST_DB_NAME", "subscriptions_test")
os.environ["WEBHOOK_SECRET"] = "test-secret"
os.environ["WEBHOOK_SIGNATURE_REQUIRED"] = "true"

import asyncpg  # noqa: E402
import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.security import compute_signature  # noqa: E402
from app.db.session import get_session, get_session_factory  # noqa: E402
from app.main import app  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TABLES = "users, payments, subscriptions, webhook_events, meetings_attendance"

settings = get_settings()

# NullPool: каждая сессия берёт свежее соединение, поэтому пул не переживает
# смену event loop между тестами.
engine = create_async_engine(settings.database_url, poolclass=NullPool)
session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _create_database() -> None:
    conn = await asyncpg.connect(
        host=settings.db_host,
        port=settings.db_port,
        user=settings.db_user,
        password=settings.db_password,
        database="postgres",
    )
    try:
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", settings.db_name
        )
        if not exists:
            await conn.execute(f'CREATE DATABASE "{settings.db_name}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session", autouse=True)
def database() -> Iterator[None]:
    asyncio.run(_create_database())
    subprocess.run(
        ["alembic", "upgrade", "head"],
        cwd=PROJECT_ROOT,
        env={**os.environ, "DB_NAME": settings.db_name},
        check=True,
        capture_output=True,
    )
    yield


@pytest.fixture(autouse=True)
async def clean_tables() -> AsyncGenerator[None, None]:
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
async def session() -> AsyncGenerator[AsyncSession, None]:
    async with session_factory() as db_session:
        yield db_session


@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    async def override_session() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as db_session:
            yield db_session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_session_factory] = lambda: session_factory

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client

    app.dependency_overrides.clear()


@pytest.fixture
async def user_id(session: AsyncSession) -> int:
    result = await session.execute(
        text("INSERT INTO users (email) VALUES ('user@example.com') RETURNING id")
    )
    new_id = result.scalar_one()
    await session.commit()
    return int(new_id)


def webhook_payload(
    user_id: int,
    payment_id: str = "abc-123",
    amount: int = 4900,
    status: str = "CONFIRMED",
) -> dict[str, Any]:
    return {"payment_id": payment_id, "user_id": user_id, "amount": amount, "status": status}


async def post_webhook(
    client: AsyncClient,
    payload: dict[str, Any] | str,
    *,
    secret: str = "test-secret",
    sign: bool = True,
) -> Any:
    body = payload.encode() if isinstance(payload, str) else json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if sign:
        headers["X-Signature"] = compute_signature(body, secret)
    return await client.post("/webhook/payment", content=body, headers=headers)
