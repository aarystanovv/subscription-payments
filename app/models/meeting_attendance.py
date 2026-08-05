from datetime import date

from sqlalchemy import BigInteger, Date, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class MeetingAttendance(Base):
    """Внешняя по отношению к сервису таблица. Создана в миграции, чтобы query.sql был проверяем."""

    __tablename__ = "meetings_attendance"
    __table_args__ = (Index("ix_meetings_attendance_user_id_date", "user_id", "date"),)

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    date: Mapped[date] = mapped_column(Date, primary_key=True)
