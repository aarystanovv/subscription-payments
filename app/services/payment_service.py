import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.payment import PaymentStatus
from app.repositories.payment import PaymentRepository, PaymentRow
from app.repositories.subscription import SubscriptionRepository, SubscriptionRow
from app.repositories.user import UserRepository
from app.schemas.webhook import PaymentWebhookRequest, PaymentWebhookResponse, WebhookResult
from app.services.exceptions import PaymentConflictError, UserNotFoundError

logger = logging.getLogger(__name__)


class PaymentService:
    def __init__(self, session: AsyncSession, period_days: int) -> None:
        self._session = session
        self._period_days = period_days
        self._users = UserRepository(session)
        self._payments = PaymentRepository(session)
        self._subscriptions = SubscriptionRepository(session)

    async def process(self, request: PaymentWebhookRequest) -> PaymentWebhookResponse:
        """Платёж и подписка меняются в одной транзакции: падение в любой точке
        откатывает всё, поэтому «деньги записаны, доступа нет» недостижимо."""
        async with self._session.begin():
            if not await self._users.exists(request.user_id):
                raise UserNotFoundError(request.user_id)

            payment = await self._payments.apply(
                payment_id=request.payment_id,
                user_id=request.user_id,
                amount=request.amount,
                status=request.status,
            )

            if payment is None:
                return await self._unchanged(request)

            self._ensure_consistent(payment, request)

            subscription: SubscriptionRow | None = None
            if request.status is PaymentStatus.CONFIRMED:
                subscription = await self._subscriptions.activate(
                    request.user_id, self._period_days
                )
            elif request.status is PaymentStatus.REFUNDED:
                subscription = await self._subscriptions.revoke(request.user_id)

            logger.info(
                "payment processed",
                extra={
                    "payment_id": request.payment_id,
                    "user_id": request.user_id,
                    "status": request.status.value,
                },
            )
            return self._response(
                request,
                WebhookResult.PROCESSED if subscription else WebhookResult.RECORDED,
                subscription,
            )

    async def _unchanged(self, request: PaymentWebhookRequest) -> PaymentWebhookResponse:
        stored = await self._payments.get(request.payment_id)
        if stored is None:
            raise RuntimeError(f"Payment {request.payment_id} vanished mid-transaction")

        self._ensure_consistent(stored, request)

        result = (
            WebhookResult.DUPLICATE if stored.status == request.status else WebhookResult.IGNORED
        )
        logger.info(
            "payment not changed",
            extra={
                "payment_id": request.payment_id,
                "stored_status": stored.status,
                "received_status": request.status.value,
                "result": result.value,
            },
        )
        return self._response(request, result, None)

    @staticmethod
    def _ensure_consistent(stored: PaymentRow, request: PaymentWebhookRequest) -> None:
        """Нужна и после разрешённого перехода статуса: DO UPDATE меняет только
        статус, поэтому подменённая сумма иначе прошла бы незамеченной."""
        if stored.user_id != request.user_id:
            raise PaymentConflictError(
                request.payment_id, "user_id", stored.user_id, request.user_id
            )
        if stored.amount != request.amount:
            raise PaymentConflictError(request.payment_id, "amount", stored.amount, request.amount)

    @staticmethod
    def _response(
        request: PaymentWebhookRequest, result: WebhookResult, subscription: SubscriptionRow | None
    ) -> PaymentWebhookResponse:
        return PaymentWebhookResponse(
            payment_id=request.payment_id,
            result=result,
            subscription_status=subscription.status if subscription else None,
            subscription_expires_at=subscription.expires_at if subscription else None,
        )
