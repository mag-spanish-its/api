"""Makes access codes and cookie tokens. Both are stored only as a hash, which cannot be turned back.

A plain SHA-256 is enough because they are long and random. It would not be for passwords people choose.
"""

import hashlib
import re
import secrets
from datetime import timedelta

ACCESS_LASTS = timedelta(days=365)  # from when the code is made; the admin can move the date
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # without 0/O and 1/I/L, which look alike


def new_access_code() -> str:
    """Like K7QF-M2XA-9RTP-4WHD."""
    return "-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(4))


def hash_access_code(code: str) -> str:
    """Capitals, spaces and dashes do not matter."""
    return hash_token(re.sub(r"[\s-]", "", code).upper())


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
