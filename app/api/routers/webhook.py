import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException, Request, status
from pydantic import ValidationError

from app.api.deps import PaymentServiceDep, SettingsDep, WebhookAuditDep
from app.core.security import verify_signature
from app.schemas.webhook import PaymentWebhookRequest, PaymentWebhookResponse
from app.services.exceptions import PaymentConflictError, UserNotFoundError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhook", tags=["webhook"])

MAX_PAYLOAD_DEPTH = 32
MAX_RAW_LENGTH = 8192


@router.post(
    "/payment",
    response_model=PaymentWebhookResponse,
    responses={
        401: {"description": "Invalid signature"},
        404: {"description": "Unknown user"},
        409: {"description": "payment_id reused with different payload"},
    },
)
async def payment_webhook(
    request: Request,
    service: PaymentServiceDep,
    audit: WebhookAuditDep,
    settings: SettingsDep,
    x_signature: Annotated[str | None, Header(alias="X-Signature")] = None,
) -> PaymentWebhookResponse:
    raw_body = await request.body()
    signature_valid = verify_signature(raw_body, x_signature, *settings.accepted_secrets)
    payload = _decode(raw_body)

    event_id = await audit.record(payload, signature_valid)

    if settings.webhook_signature_required and not signature_valid:
        await audit.finish(event_id, "unauthorized", "invalid or missing X-Signature")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid signature")

    try:
        data = PaymentWebhookRequest.model_validate(payload)
    except ValidationError as exc:
        # Без include_input: эхо невалидного ввода ломается на том же, из-за чего
        # ввод и отклонён. Полное тело всегда есть в webhook_events.payload.
        detail = exc.errors(include_url=False, include_input=False, include_context=False)
        await audit.finish(event_id, "invalid_payload", json.dumps(detail, ensure_ascii=False))
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail) from exc

    try:
        response = await service.process(data)
    except UserNotFoundError as exc:
        await audit.finish(event_id, "user_not_found", str(exc))
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except PaymentConflictError as exc:
        await audit.finish(event_id, "conflict", str(exc))
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except Exception as exc:
        # 5xx — единственный класс ответов, на которые банк должен ретраить.
        await audit.finish(event_id, "error", repr(exc))
        logger.exception("webhook processing failed", extra={"event_id": event_id})
        raise

    await audit.finish(event_id, response.result.value)
    return response


def _decode(raw_body: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(raw_body)
    except (ValueError, RecursionError):
        return _unparsed(raw_body)
    if _deeper_than(payload, MAX_PAYLOAD_DEPTH):
        return _unparsed(raw_body)
    return payload if isinstance(payload, dict) else {"__raw__": payload}


def _unparsed(raw_body: bytes) -> dict[str, Any]:
    return {"__raw__": raw_body.decode("utf-8", errors="replace")[:MAX_RAW_LENGTH]}


def _deeper_than(payload: Any, limit: int) -> bool:
    """Проверяется любой payload, не только объект: журнал рекурсивно обходит и
    массивы. Обход итеративный — рекурсивный упал бы на том же, что проверяет."""
    stack: list[tuple[Any, int]] = [(payload, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > limit:
            return True
        if isinstance(node, dict):
            stack.extend((value, depth + 1) for value in node.values())
        elif isinstance(node, list):
            stack.extend((item, depth + 1) for item in node)
    return False
