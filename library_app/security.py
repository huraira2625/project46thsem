"""Encryption helpers for highly sensitive staff data.

National ID values must never be stored in plaintext. Configure
STAFF_DATA_ENCRYPTION_KEY as a Fernet key in each deployment environment.
"""
import os

from cryptography.fernet import Fernet, InvalidToken


def _fernet():
    key = os.environ.get("STAFF_DATA_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError(
            "STAFF_DATA_ENCRYPTION_KEY must be configured before handling staff NID data."
        )
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise RuntimeError("STAFF_DATA_ENCRYPTION_KEY is not a valid Fernet key.") from exc


def encrypt_staff_identifier(value):
    """Return an authenticated encrypted representation of a staff identifier."""
    normalized = (value or "").strip()
    if not normalized:
        raise ValueError("A national ID number is required.")
    return _fernet().encrypt(normalized.encode("utf-8")).decode("ascii")


def decrypt_staff_identifier(ciphertext):
    """Decrypt a staff identifier; fail closed if the key or ciphertext is invalid."""
    if not ciphertext:
        return ""
    try:
        return _fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, UnicodeEncodeError) as exc:
        raise RuntimeError("Staff national ID data could not be decrypted.") from exc
