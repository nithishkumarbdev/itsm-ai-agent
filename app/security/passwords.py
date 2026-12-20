"""Password hashing with scrypt from the standard library (a memory-hard KDF, no extra dependency).

Stored format:  scrypt$N$r$p$<salt, urlsafe base64>$<hash, urlsafe base64>
The parameters are stored with each hash, so they can be raised later and old hashes still verify
(`needs_rehash` tells the caller when to upgrade one after a successful login).
"""

import base64
import binascii
import hashlib
import hmac
import secrets

# OWASP's minimum scrypt configurations include N=2**15, r=8, p=3.
N, R, P = 2**15, 8, 3
SALT_BYTES = 16
KEY_BYTES = 32
MAX_MEMORY = 256 * 1024 * 1024  # scrypt needs about 128 * N * r bytes (32 MiB here); leave headroom
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256  # bounds the work an attacker can force with one request


class WeakPassword(ValueError):
    """The password does not meet the minimum rules. The message is safe to show."""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def check_strength(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise WeakPassword(f"The password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise WeakPassword(f"The password must be at most {MAX_PASSWORD_LENGTH} characters long.")
    if len(set(password)) < 5:
        raise WeakPassword("The password is too repetitive.")


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=KEY_BYTES, maxmem=MAX_MEMORY)


def hash_password(password: str) -> str:
    check_strength(password)
    salt = secrets.token_bytes(SALT_BYTES)
    return f"scrypt${N}${R}${P}${_b64(salt)}${_b64(_derive(password, salt, N, R, P))}"


def _parse(stored: str):
    scheme, n, r, p, salt, digest = stored.split("$")
    if scheme != "scrypt":
        raise ValueError("unknown scheme")
    return int(n), int(r), int(p), _unb64(salt), _unb64(digest)


def verify_password(password: str, stored: str) -> bool:
    """True only for the right password. A malformed stored value is just False, never an exception."""
    if len(password) > MAX_PASSWORD_LENGTH:
        return False
    try:
        n, r, p, salt, expected = _parse(stored)
        actual = _derive(password, salt, n, r, p)
    except (ValueError, binascii.Error, MemoryError):
        return False
    return hmac.compare_digest(actual, expected)


def needs_rehash(stored: str) -> bool:
    try:
        n, r, p, _, _ = _parse(stored)
    except (ValueError, binascii.Error):
        return True
    return (n, r, p) != (N, R, P)


# A hash of a random password, used to spend the same time when the user does not exist, so a
# login attempt does not reveal which usernames are real.
DUMMY_HASH = hash_password(secrets.token_urlsafe(24))
