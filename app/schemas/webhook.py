from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.payment import PaymentStatus

BIGINT_MAX = 2**63 - 1


class PaymentWebhookRequest(BaseModel):
    """Границы полей повторяют границы колонок в БД: иначе значение упадёт на INSERT,
    а 5xx заставит банк вечно ретраить запрос, который принять невозможно."""

    model_config = ConfigDict(extra="ignore")

    payment_id: str = Field(min_length=1, max_length=128)
    user_id: int = Field(gt=0, le=BIGINT_MAX)
    amount: int = Field(gt=0, le=BIGINT_MAX, description="Сумма в минорных единицах")
    status: PaymentStatus

    @field_validator("payment_id")
    @classmethod
    def must_be_storable(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("payment_id must not contain NUL bytes")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("payment_id must be valid UTF-8") from exc
        return value


class WebhookResult(StrEnum):
    PROCESSED = "processed"
    RECORDED = "recorded"
    DUPLICATE = "duplicate"
    IGNORED = "ignored"


class PaymentWebhookResponse(BaseModel):
    payment_id: str
    result: WebhookResult
    subscription_status: str | None = None
    subscription_expires_at: datetime | None = None
