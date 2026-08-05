from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.subscription import Subscription, SubscriptionStatus


@dataclass(frozen=True, slots=True)
class SubscriptionRow:
    status: str
    expires_at: datetime


class SubscriptionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def activate(self, user_id: int, period_days: int) -> SubscriptionRow:
        """Срок считает БД, иначе между чтением и записью возможна гонка.
        GREATEST — продление накопительное: досрочная оплата не сжигает оплаченные дни."""
        period = func.make_interval(0, 0, 0, period_days)
        stmt = (
            insert(Subscription)
            .values(
                user_id=user_id,
                status=SubscriptionStatus.ACTIVE.value,
                expires_at=func.now() + period,
            )
            .on_conflict_do_update(
                index_elements=[Subscription.user_id],
                set_={
                    "status": SubscriptionStatus.ACTIVE.value,
                    "expires_at": func.greatest(Subscription.expires_at, func.now()) + period,
                    "updated_at": func.now(),
                },
            )
            .returning(Subscription.status, Subscription.expires_at)
        )
        row = (await self._session.execute(stmt)).one()
        return SubscriptionRow(*row)

    async def revoke(self, user_id: int) -> SubscriptionRow | None:
        stmt = (
            update(Subscription)
            .where(Subscription.user_id == user_id)
            .values(
                status=SubscriptionStatus.CANCELLED.value,
                expires_at=func.now(),
                updated_at=func.now(),
            )
            .returning(Subscription.status, Subscription.expires_at)
        )
        row = (await self._session.execute(stmt)).first()
        return SubscriptionRow(*row) if row is not None else None
