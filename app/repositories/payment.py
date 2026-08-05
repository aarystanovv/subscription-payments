from dataclasses import dataclass

from sqlalchemy import Row, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.payment import Payment, PaymentStatus, sources_for


@dataclass(frozen=True, slots=True)
class PaymentRow:
    id: int
    payment_id: str
    user_id: int
    amount: int
    status: str


def _to_row(row: Row[tuple[int, str, int, int, str]] | None) -> PaymentRow | None:
    if row is None:
        return None
    return PaymentRow(*row)


class PaymentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def apply(
        self, *, payment_id: str, user_id: int, amount: int, status: PaymentStatus
    ) -> PaymentRow | None:
        """Вставляет платёж либо переводит в новый статус, если переход разрешён.

        None означает, что состояние не изменилось: повтор либо запрещённый переход.
        Конкурентные дубли сериализует сам уникальный индекс по payment_id.
        """
        stmt = insert(Payment).values(
            payment_id=payment_id, user_id=user_id, amount=amount, status=status.value
        )
        sources = sources_for(status)
        if sources:
            stmt = stmt.on_conflict_do_update(
                index_elements=[Payment.payment_id],
                set_={"status": status.value, "updated_at": func.now()},
                where=Payment.status.in_(sources),
            )
        else:
            stmt = stmt.on_conflict_do_nothing(index_elements=[Payment.payment_id])

        result = await self._session.execute(
            stmt.returning(
                Payment.id, Payment.payment_id, Payment.user_id, Payment.amount, Payment.status
            )
        )
        return _to_row(result.first())

    async def get(self, payment_id: str) -> PaymentRow | None:
        stmt = select(
            Payment.id, Payment.payment_id, Payment.user_id, Payment.amount, Payment.status
        ).where(Payment.payment_id == payment_id)
        return _to_row((await self._session.execute(stmt)).first())
