"""FastAPI dependencies that protect endpoints. Tests replace `current_principal` (see tests/conftest.py)."""

from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.security import service, tokens
from app.security.roles import Permission, allowed
from app.security.service import Principal

SESSION_COOKIE = "itsm_session"
CSRF_HEADER = "X-CSRF-Token"
STATE_CHANGING = {"POST", "PUT", "PATCH", "DELETE"}


def current_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    """401 without a valid session; 403 for a state-changing request without the session's CSRF token.

    The CSRF check is here, not per route, so no protected endpoint can forget it. A forged cross-site
    request carries the cookie but cannot know the token, because the token is only in a response that
    CORS lets nobody but the dashboard read.
    """
    principal = service.resolve_session(db, request.cookies.get(SESSION_COOKIE))
    if principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated.")
    if request.method in STATE_CHANGING and not tokens.equal(request.headers.get(CSRF_HEADER), principal.csrf_token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Missing or invalid CSRF token.")
    return principal


def require(permission: Permission) -> Callable[..., Principal]:
    """A dependency that needs a signed-in user whose role grants `permission`."""

    def dependency(principal: Principal = Depends(current_principal)) -> Principal:
        if not allowed(principal.role, permission):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your role may not do this.")
        return principal

    return dependency
