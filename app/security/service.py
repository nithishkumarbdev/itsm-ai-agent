"""Login and session logic. The password and token rules are in the pure modules next to this one."""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.ticket import utcnow
from app.models.user import User, UserSession
from app.security import tokens
from app.security.lockout import after_failure, is_locked, session_is_valid
from app.security.passwords import DUMMY_HASH, hash_password, needs_rehash, verify_password

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Principal:
    """Who is making the request, as proven by a valid session. Never built from client-supplied data."""

    user_id: uuid.UUID
    username: str
    role: str
    session_id: uuid.UUID | None
    csrf_token: str


def normalise_username(username: str) -> str:
    return username.strip().lower()


def authenticate(db: Session, username: str, password: str, now: datetime | None = None) -> User | None:
    """The user if the credentials are right and the account may log in, else None.

    Every failure looks the same to the caller (no hint whether the user exists, is inactive or is locked)
    and costs about the same time, because a password hash is checked in every case.
    """
    now = now or utcnow()
    user = db.scalar(select(User).where(User.username == normalise_username(username)))
    if user is None or not user.is_active or is_locked(user.locked_until, now):
        verify_password(password, DUMMY_HASH)
        return None
    if not verify_password(password, user.password_hash):
        user.failed_attempts, user.locked_until = after_failure(user.failed_attempts, now)
        db.commit()  # the caller is about to answer 401; the failure count must survive that
        if user.locked_until:
            logger.warning("account locked after repeated failed logins user_id=%s", user.id)
        return None
    user.failed_attempts, user.locked_until, user.last_login_at = 0, None, now
    if needs_rehash(user.password_hash):  # parameters were raised since this hash was made
        user.password_hash = hash_password(password)
    return user


def create_session(db: Session, user: User, now: datetime | None = None) -> tuple[str, UserSession]:
    """(the token for the cookie, the stored session). Only the token's hash is stored."""
    now = now or utcnow()
    token, token_hash = tokens.new_session_token()
    session = UserSession(
        user_id=user.id,
        token_hash=token_hash,
        csrf_token=tokens.new_csrf_token(),
        created_at=now,
        expires_at=now + timedelta(hours=settings.session_ttl_hours),
    )
    db.add(session)
    db.flush()
    return token, session


def resolve_session(db: Session, token: str | None, now: datetime | None = None) -> Principal | None:
    """The principal for a cookie token, or None for anything unknown, expired, revoked or deactivated."""
    if not token:
        return None
    now = now or utcnow()
    session = db.scalar(select(UserSession).where(UserSession.token_hash == tokens.hash_token(token)))
    if session is None or not session_is_valid(session.expires_at, session.revoked_at, now):
        return None
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        return None
    return Principal(user.id, user.username, user.role, session.id, session.csrf_token)


def revoke_session(db: Session, token: str | None, now: datetime | None = None) -> None:
    if not token:
        return
    db.execute(
        update(UserSession)
        .where(UserSession.token_hash == tokens.hash_token(token), UserSession.revoked_at.is_(None))
        .values(revoked_at=now or utcnow())
    )


def revoke_all_sessions(db: Session, user_id: uuid.UUID, now: datetime | None = None) -> None:
    """Used when a password changes or an account is deactivated: every login of that user ends."""
    db.execute(
        update(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None)).values(revoked_at=now or utcnow())
    )
