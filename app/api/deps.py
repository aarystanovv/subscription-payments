from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import get_session, get_session_factory
from app.services.payment_service import PaymentService
from app.services.webhook_audit import WebhookAuditService

SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
SessionFactoryDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_session_factory)]


def get_payment_service(session: SessionDep, settings: SettingsDep) -> PaymentService:
    return PaymentService(session, settings.subscription_period_days)


def get_audit_service(session_factory: SessionFactoryDep) -> WebhookAuditService:
    return WebhookAuditService(session_factory)


PaymentServiceDep = Annotated[PaymentService, Depends(get_payment_service)]
WebhookAuditDep = Annotated[WebhookAuditService, Depends(get_audit_service)]
