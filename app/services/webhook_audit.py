import logging
from typing import Any

from sqlalchemy import func, insert, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.webhook_event import WebhookEvent

logger = logging.getLogger(__name__)

PAYMENT_ID_MAX_LENGTH = 128
ERROR_MAX_LENGTH = 4000


def _storable(value: str) -> str:
    """Убирает то, что PostgreSQL не примет: NUL и непарные суррогаты UTF-16."""
    return value.replace("\x00", "").encode("utf-8", "ignore").decode("utf-8")


def _sanitize(value: Any) -> Any:
    if isinstance(value, str):
        return _storable(value)
    if isinstance(value, dict):
        return {_sanitize(k): _sanitize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    return value


class WebhookAuditService:
    """Пишет журнал в собственной транзакции, вне бизнес-транзакции.

    Аудит не должен откатываться вместе с ошибкой обработки, поэтому не имеет
    права упасть ни на каком входе: значения чистятся и обрезаются, а не отклоняются.
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def record(self, payload: dict[str, Any], signature_valid: bool) -> int:
        safe_payload = _sanitize(payload)
        payment_id = safe_payload.get("payment_id")
        stmt = (
            insert(WebhookEvent)
            .values(
                # Колонка — ключ для поиска, полное значение остаётся в payload.
                payment_id=(
                    payment_id[:PAYMENT_ID_MAX_LENGTH] if isinstance(payment_id, str) else None
                ),
                payload=safe_payload,
                signature_valid=signature_valid,
            )
            .returning(WebhookEvent.id)
        )
        async with self._session_factory() as session, session.begin():
            return (await session.execute(stmt)).scalar_one()

    async def finish(self, event_id: int, result: str, error: str | None = None) -> None:
        """Отказ дозаписи не подменяет исход обработки: платёж уже зафиксирован,
        и 5xx заставил бы банк ретраить успешную доставку. Недописанная строка
        видна как result IS NULL — по этому условию и сделан мониторинг."""
        stmt = (
            update(WebhookEvent)
            .where(WebhookEvent.id == event_id)
            .values(
                result=result,
                error=_storable(error)[:ERROR_MAX_LENGTH] if error else None,
                # Время всегда из БД: часы приложения и БД расходятся, а журнал
                # сопоставляют именно с received_at и created_at платежей.
                processed_at=func.now(),
            )
        )
        try:
            async with self._session_factory() as session, session.begin():
                await session.execute(stmt)
        except Exception:
            logger.exception(
                "audit finish failed", extra={"event_id": event_id, "audit_result": result}
            )
