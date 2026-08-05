import hashlib
import hmac

SIGNATURE_PREFIX = "sha256="


def compute_signature(body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"{SIGNATURE_PREFIX}{digest}"


def verify_signature(body: bytes, signature: str | None, *secrets: str) -> bool:
    """Принимает несколько секретов сразу: иначе ротация требует одномоментной
    смены с обеих сторон, а всё, что банк отправит в этот зазор, получит 401."""
    if not signature:
        return False
    return any(
        hmac.compare_digest(compute_signature(body, secret), signature)
        for secret in secrets
        if secret
    )
