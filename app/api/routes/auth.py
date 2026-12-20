import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.database import get_db
from app.schemas.auth import LoginRequest, SessionRead
from app.security import service
from app.security.deps import SESSION_COOKIE, current_principal
from app.security.service import Principal

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

INVALID_LOGIN = "Invalid username or password."


def _cookie_options() -> dict:
    return {
        "max_age": settings.session_ttl_hours * 3600,
        "httponly": True,  # not readable by page scripts, so an XSS bug cannot steal the session
        "secure": settings.session_cookie_secure,  # TLS only when the dashboard is served over HTTPS
        "samesite": "lax",
        "path": "/",
    }


@router.post("/login", response_model=SessionRead, responses={401: {"description": "Wrong credentials, inactive or locked account."}})
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    """Sign in. Sets an HTTP-only session cookie and returns the CSRF token for later requests."""
    user = service.authenticate(db, payload.username, payload.password)
    if user is None:
        logger.info("login failed")  # no username or password in the log
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_LOGIN)
    token, session = service.create_session(db, user)
    db.commit()
    response.set_cookie(SESSION_COOKIE, token, **_cookie_options())
    logger.info("login ok user_id=%s role=%s", user.id, user.role)
    return SessionRead(username=user.username, role=user.role, csrf_token=session.csrf_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    _principal: Principal = Depends(current_principal),  # also enforces the CSRF token
    db: Session = Depends(get_db),
):
    """End this session: it stops working immediately, even if the cookie is copied elsewhere."""
    service.revoke_session(db, request.cookies.get(SESSION_COOKIE))
    db.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@router.get("/me", response_model=SessionRead, responses={401: {"description": "Not signed in."}})
def me(principal: Principal = Depends(current_principal)):
    """The signed-in user and the CSRF token: the dashboard calls this when it loads."""
    return SessionRead(username=principal.username, role=principal.role, csrf_token=principal.csrf_token)
