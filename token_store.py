"""Encrypted server-side persistence for the personal-use Kite access token.

The Fernet encryption key is supplied separately through
KITE_TOKEN_ENCRYPTION_KEY (normally in the VPS .env file). The key is never
stored in the token data volume or in this source tree.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
TOKEN_FILE = DATA_DIR / "kite_session.enc"
_LEGACY_TOKEN_FILE = DATA_DIR / "kite_session.json"
_FORMAT_VERSION = 1


def _fernet() -> Fernet:
    key = os.environ.get("KITE_TOKEN_ENCRYPTION_KEY", "").strip()
    if not key:
        raise RuntimeError(
            "KITE_TOKEN_ENCRYPTION_KEY સેટ નથી. VPSની .env ફાઇલમાં Fernet key ઉમેરો."
        )
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise RuntimeError("KITE_TOKEN_ENCRYPTION_KEY માન્ય Fernet key નથી.") from exc


def _write_encrypted(payload: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    plaintext = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    encrypted = _fernet().encrypt(plaintext)
    fd, tmp_name = tempfile.mkstemp(prefix="kite_session_", suffix=".tmp", dir=str(DATA_DIR))
    try:
        if os.name != "nt":
            os.chmod(tmp_name, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(encrypted)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, TOKEN_FILE)
        if os.name != "nt":
            os.chmod(TOKEN_FILE, 0o600)
    finally:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)


def save_kite_session(access_token: str, user_name: str = "Zerodha User", api_key: str = "") -> None:
    if not access_token:
        raise ValueError("Access Token ખાલી છે.")
    payload = {
        "access_token": access_token,
        "user_name": user_name or "Zerodha User",
        "api_key": api_key,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "format_version": _FORMAT_VERSION,
    }
    _write_encrypted(payload)


def load_kite_session(api_key: str = "") -> dict:
    # One-time migration from the earlier plaintext JSON token store.
    if not TOKEN_FILE.exists() and _LEGACY_TOKEN_FILE.exists():
        legacy = json.loads(_LEGACY_TOKEN_FILE.read_text(encoding="utf-8"))
        if isinstance(legacy, dict) and legacy.get("access_token"):
            if api_key and legacy.get("api_key") and legacy.get("api_key") != api_key:
                return {}
            migrated = dict(legacy)
            migrated["format_version"] = _FORMAT_VERSION
            _write_encrypted(migrated)
            _LEGACY_TOKEN_FILE.unlink(missing_ok=True)
            return migrated
        _LEGACY_TOKEN_FILE.unlink(missing_ok=True)
        return {}
    if not TOKEN_FILE.exists():
        return {}
    try:
        raw = TOKEN_FILE.read_bytes()
        plaintext = _fernet().decrypt(raw)
        data = json.loads(plaintext.decode("utf-8"))
        if not isinstance(data, dict) or not data.get("access_token"):
            return {}
        if api_key and data.get("api_key") and data.get("api_key") != api_key:
            return {}
        return data
    except InvalidToken:
        # Fail closed: never treat an unreadable or tampered encrypted token as valid.
        return {}
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return {}


def clear_kite_session() -> None:
    try:
        TOKEN_FILE.unlink(missing_ok=True)
    except OSError:
        pass
