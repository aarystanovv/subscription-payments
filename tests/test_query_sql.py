from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

QUERY = (Path(__file__).resolve().parents[1] / "query.sql").read_text()


async def _user(session: AsyncSession, email: str) -> int:
    result = await session.execute(
        text("INSERT INTO users (email) VALUES (:email) RETURNING id"), {"email": email}
    )
    return int(result.scalar_one())


async def _subscription(session: AsyncSession, user_id: int, status: str, days: int) -> None:
    await session.execute(
        text(
            "INSERT INTO subscriptions (user_id, status, expires_at)"
            " VALUES (:user_id, :status, :expires_at)"
        ),
        {
            "user_id": user_id,
            "status": status,
            "expires_at": datetime.now(timezone.utc) + timedelta(days=days),
        },
    )


async def _attendance(session: AsyncSession, user_id: int, days_ago: int) -> None:
    await session.execute(
        text("INSERT INTO meetings_attendance (user_id, date) VALUES (:user_id, :date)"),
        {"user_id": user_id, "date": date.today() - timedelta(days=days_ago)},
    )


async def test_selects_only_inactive_users_with_active_subscription(session: AsyncSession) -> None:
    silent = await _user(session, "silent@example.com")
    await _subscription(session, silent, "active", 10)

    long_silent = await _user(session, "long-silent@example.com")
    await _subscription(session, long_silent, "active", 20)
    await _attendance(session, long_silent, days_ago=45)

    attending = await _user(session, "attending@example.com")
    await _subscription(session, attending, "active", 10)
    await _attendance(session, attending, days_ago=5)

    expired = await _user(session, "expired@example.com")
    await _subscription(session, expired, "active", -1)

    cancelled = await _user(session, "cancelled@example.com")
    await _subscription(session, cancelled, "cancelled", 10)

    await _user(session, "no-subscription@example.com")

    await session.commit()

    rows = (await session.execute(text(QUERY))).all()

    assert {row.email for row in rows} == {"silent@example.com", "long-silent@example.com"}


async def test_attendance_exactly_30_days_ago_excludes_user(session: AsyncSession) -> None:
    user_id = await _user(session, "edge@example.com")
    await _subscription(session, user_id, "active", 10)
    await _attendance(session, user_id, days_ago=30)
    await session.commit()

    rows = (await session.execute(text(QUERY))).all()

    assert rows == []
