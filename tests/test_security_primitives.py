"""Password hashing, session tokens, roles and lockout rules: pure functions, no database needed."""

import time
from datetime import datetime, timedelta, timezone

import pytest

from app.security import lockout, passwords, tokens
from app.security.roles import Permission, Role, allowed

GOOD = "correct horse battery staple"
NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------- passwords
def test_a_password_verifies_and_a_wrong_one_does_not():
    stored = passwords.hash_password(GOOD)
    assert passwords.verify_password(GOOD, stored)
    assert not passwords.verify_password(GOOD + "x", stored)
    assert not passwords.verify_password("", stored)


def test_the_hash_never_contains_the_password_and_is_salted():
    first, second = passwords.hash_password(GOOD), passwords.hash_password(GOOD)
    assert GOOD not in first and first != second  # a new salt every time
    assert first.startswith(f"scrypt${passwords.N}${passwords.R}${passwords.P}$")


@pytest.mark.parametrize("stored", ["", "plain-text", "scrypt$x$y$z$a$b", "scrypt$16384$8$1$!!!$???", "md5$1$2$3$4$5", "a$b$c"])
def test_a_malformed_stored_hash_is_a_failed_login_never_an_exception(stored):
    assert passwords.verify_password(GOOD, stored) is False


def test_an_enormous_password_is_refused_without_doing_the_work():
    stored = passwords.hash_password(GOOD)
    started = time.perf_counter()
    assert passwords.verify_password("x" * 100_000, stored) is False
    refused = time.perf_counter() - started
    started = time.perf_counter()
    passwords.verify_password(GOOD, stored)
    real = time.perf_counter() - started
    assert refused < real / 5  # refused up front: a fraction of one real verification


@pytest.mark.parametrize("weak", ["short", "a" * 11, "aaaaaaaaaaaaaaaa", "ab" * 6, "x" * 300])
def test_weak_passwords_are_rejected_with_a_safe_message(weak):
    with pytest.raises(passwords.WeakPassword):
        passwords.hash_password(weak)


def test_old_parameters_still_verify_and_are_flagged_for_an_upgrade():
    import base64, hashlib, secrets
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(GOOD.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32, maxmem=passwords.MAX_MEMORY)
    b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
    old = f"scrypt${2**14}$8$1${b64(salt)}${b64(digest)}"
    assert passwords.verify_password(GOOD, old) is True
    assert passwords.needs_rehash(old) is True
    assert passwords.needs_rehash(passwords.hash_password(GOOD)) is False
    assert passwords.needs_rehash("garbage") is True


def test_the_dummy_hash_is_a_real_hash_that_matches_no_chosen_password():
    assert passwords.verify_password(GOOD, passwords.DUMMY_HASH) is False
    assert not passwords.needs_rehash(passwords.DUMMY_HASH)  # same cost as a real one


# ---------------------------------------------------------------- tokens
def test_only_a_hash_of_the_session_token_is_stored():
    token, stored = tokens.new_session_token()
    assert stored == tokens.hash_token(token) and token not in stored and len(stored) == 64
    other, other_stored = tokens.new_session_token()
    assert token != other and stored != other_stored


def test_csrf_tokens_are_unique_and_compared_safely():
    a, b = tokens.new_csrf_token(), tokens.new_csrf_token()
    assert a != b and len(a) >= 40
    assert tokens.equal(a, a) and not tokens.equal(a, b)
    assert not tokens.equal(None, a) and not tokens.equal(a, None) and not tokens.equal("", "")


# ---------------------------------------------------------------- roles
def test_operator_works_tickets_but_cannot_manage_knowledge_or_users():
    assert allowed("operator", Permission.VIEW) and allowed("operator", Permission.WORK_TICKETS)
    assert not allowed("operator", Permission.MANAGE_KNOWLEDGE) and not allowed("operator", Permission.MANAGE_USERS)


def test_admin_has_every_permission():
    assert all(allowed(Role.ADMIN, p) for p in Permission)


@pytest.mark.parametrize("role", ["", "root", "ADMIN", None, "superuser", "viewer"])
def test_an_unknown_role_is_denied_everything(role):
    assert not any(allowed(role, p) for p in Permission)


# ---------------------------------------------------------------- lockout and sessions
def test_the_account_locks_after_repeated_failures_and_the_count_resets():
    failures, locked = 0, None
    for attempt in range(1, lockout.MAX_FAILURES):
        failures, locked = lockout.after_failure(failures, NOW)
        assert failures == attempt and locked is None
    failures, locked = lockout.after_failure(failures, NOW)
    assert failures == 0 and locked == NOW + lockout.LOCK_FOR


def test_a_lock_expires():
    until = NOW + timedelta(minutes=15)
    assert lockout.is_locked(until, NOW) and lockout.is_locked(until, until - timedelta(seconds=1))
    assert not lockout.is_locked(until, until) and not lockout.is_locked(None, NOW)


def test_a_session_is_valid_only_before_expiry_and_while_not_revoked():
    expires = NOW + timedelta(hours=8)
    assert lockout.session_is_valid(expires, None, NOW)
    assert not lockout.session_is_valid(expires, None, expires)  # expired exactly now
    assert not lockout.session_is_valid(expires, NOW, NOW)  # logged out
