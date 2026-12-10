"""Encryption of question papers and answer keys at rest.

The key comes from WS_EXAM_KEY (a Fernet key) when set; otherwise it is derived from SECRET_KEY.
Unlike `apps.core.crypto`, a failure here is loud: a paper that cannot be opened must never be
mistaken for an empty one.
"""
import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


class ExamKeyError(Exception):
    """The stored paper cannot be opened with the current key."""


def _fernet():
    key = settings.EXAMS.get("KEY") or ""
    if key:
        try:
            return Fernet(key)
        except (ValueError, TypeError):  # any passphrase works: it is hashed into a key
            return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"wikischolar-exams:" + key.encode()).digest()))
    digest = hashlib.sha256(b"wikischolar-exams:" + settings.SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def seal(value):
    """Encrypt any JSON-serialisable value."""
    return _fernet().encrypt(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).decode()


def unseal(token):
    try:
        return json.loads(_fernet().decrypt(token.encode()).decode())
    except (InvalidToken, ValueError) as e:
        raise ExamKeyError("This paper was stored with a different key (WS_EXAM_KEY or DJANGO_SECRET_KEY has changed).") from e


def fingerprint(value):
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
