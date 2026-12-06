import secrets

from fastapi import Header, HTTPException, status

from app.core.config import settings


def require_integration_key(x_integration_key: str | None = Header(default=None)) -> None:
    """Allow a request only if it carries the configured integration key.

    Not configured -> 503 (the endpoints are disabled, never open). Missing or wrong -> 401.
    The comparison is constant-time so response timing does not leak the key.
    """
    configured = settings.integration_api_key
    if configured is None or not configured.get_secret_value():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Integration endpoints are not configured")
    if x_integration_key is None or not secrets.compare_digest(
        x_integration_key.encode(), configured.get_secret_value().encode()
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing integration key")
