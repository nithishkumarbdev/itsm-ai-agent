"""User administration: what `python -m scripts.manage_users` does. There is deliberately no HTTP endpoint for
this, so an attacker (or a bug) in the web application cannot create an administrator."""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User
from app.security.passwords import hash_password
from app.security.roles import Role
from app.security.service import normalise_username, revoke_all_sessions

USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._@-]{2,99}$")


class UserError(ValueError):
    """A problem with the request that is safe to show to the administrator."""


def create_user(db: Session, username: str, password: str, role: str) -> User:
    username = normalise_username(username)
    if not USERNAME_PATTERN.match(username):
        raise UserError("The username must be 3 to 100 characters: lower-case letters, digits and . _ @ - (starting with a letter or digit).")
    if role not in {r.value for r in Role}:
        raise UserError(f"The role must be one of: {', '.join(r.value for r in Role)}.")
    if db.scalar(select(User.id).where(User.username == username)):
        raise UserError(f"The user '{username}' already exists. Use set-password to change the password.")
    user = User(username=username, password_hash=hash_password(password), role=role, is_active=True, failed_attempts=0)
    db.add(user)
    db.flush()
    return user


def get_user(db: Session, username: str) -> User:
    user = db.scalar(select(User).where(User.username == normalise_username(username)))
    if user is None:
        raise UserError(f"There is no user '{normalise_username(username)}'.")
    return user


def set_password(db: Session, username: str, password: str) -> User:
    """New password; every login of that user ends and any lock is cleared."""
    user = get_user(db, username)
    user.password_hash = hash_password(password)
    user.failed_attempts, user.locked_until = 0, None
    revoke_all_sessions(db, user.id)
    return user


def set_active(db: Session, username: str, active: bool) -> User:
    """Deactivating also ends every login of that user."""
    user = get_user(db, username)
    user.is_active = active
    if not active:
        revoke_all_sessions(db, user.id)
    return user


def any_admin_exists(db: Session) -> bool:
    return db.scalar(select(User.id).where(User.role == Role.ADMIN.value, User.is_active.is_(True)).limit(1)) is not None


def list_users(db: Session) -> list[User]:
    return list(db.scalars(select(User).order_by(User.username)))
