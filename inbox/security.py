import hashlib
import hmac


def sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def is_authentic(body: bytes, secret: str, received: str) -> bool:
    # Compare bytes: compare_digest raises on non-ASCII text, which a caller could send.
    return hmac.compare_digest(sign(body, secret).encode(), received.encode("utf-8", "replace"))
