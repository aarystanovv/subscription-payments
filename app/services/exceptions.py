class WebhookProcessingError(Exception):
    pass


class UserNotFoundError(WebhookProcessingError):
    def __init__(self, user_id: int) -> None:
        super().__init__(f"User {user_id} not found")
        self.user_id = user_id


class PaymentConflictError(WebhookProcessingError):
    """Тот же payment_id пришёл с другим user_id или суммой."""

    def __init__(self, payment_id: str, field: str, stored: object, received: object) -> None:
        super().__init__(
            f"Payment {payment_id} already stored with {field}={stored!r}, received {received!r}"
        )
        self.payment_id = payment_id
