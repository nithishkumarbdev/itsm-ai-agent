"""Session and CSRF tokens. Only a SHA-256 of the session token is ever stored, so a copy of the
database does not contain usable sessions."""

import hashlib
import hmac
import secrets


def new_session_token() -> tuple[str, str]:
    """(the token to put in the cookie, the hash to store)."""
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def equal(a: str | None, b: str | None) -> bool:
    """Constant-time comparison that treats a missing value as a mismatch."""
    if not a or not b:
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))
