import os

from cryptography.fernet import Fernet, InvalidToken


def _fernet():
    key = os.environ.get("STAFF_DATA_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError("STAFF_DATA_ENCRYPTION_KEY is not configured.")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        raise RuntimeError("STAFF_DATA_ENCRYPTION_KEY is invalid.") from None


def encrypt_nid(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("A valid NID value is required.")
    return _fernet().encrypt(value.strip().encode("utf-8")).decode("ascii")


def decrypt_nid(value):
    if not isinstance(value, str) or not value:
        raise ValueError("An encrypted NID value is required.")
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeEncodeError, ValueError):
        raise ValueError("The stored NID could not be decrypted.") from None
