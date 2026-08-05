from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SubscriptionStatus(StrEnum):
    ACTIVE = "active"
    CANCELLED = "cancelled"


STATUS_VALUES_SQL = ", ".join(f"'{status.value}'" for status in SubscriptionStatus)


class Subscription(Base):
    """`status` — отменена подписка или нет, `expires_at` — до какого момента оплачена.

    Доступ определяют оба поля вместе: 'active' с истёкшим сроком означает
    «не отменена, но срок вышел». Отдельного 'expired' нет намеренно — его
    пришлось бы кем-то проставлять, и это состояние всегда отставало бы от времени.
    """

    __tablename__ = "subscriptions"
    __table_args__ = (
        CheckConstraint(f"status IN ({STATUS_VALUES_SQL})", name="ck_subscriptions_status"),
        Index("ix_subscriptions_status_expires_at", "status", "expires_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
