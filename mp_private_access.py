"""Personal-use owner gate. Fail closed if no valid server-side password verifier.

No passwords in source, reports, backup or database. Use hosting-level private
access too; this gate does not manage GitHub/Streamlit account permissions.
"""
from __future__ import annotations

import hashlib
import hmac
import math
import re
import secrets
import time
from collections import deque
from threading import Lock

AUTH_KEY = "mp_owner_auth_v491"
HASH_SETTING = "MP_APP_PASSWORD_HASH"
SESSION_SECONDS = 8 * 60 * 60
MIN_PASSWORD_LENGTH = 20
MAX_PASSWORD_BYTES = 256
N, R, P = 2**15, 8, 3
SALT_BYTES, HASH_BYTES = 16, 32
MAX_MEMORY = 96 * 1024 * 1024
PREFIX = f"scrypt${N}${R}${P}$"
_PATTERN = re.compile(re.escape(PREFIX) + r"([0-9a-f]{32})\$([0-9a-f]{64})\Z")


def parse_verifier(value):
    if not isinstance(value, str):
        return None
    match = _PATTERN.fullmatch(value)
    if match is None:
        return None
    return bytes.fromhex(match[1]), bytes.fromhex(match[2])


def password_bytes(password):
    if not isinstance(password, str):
        return None
    try:
        raw = password.encode("utf-8")
    except UnicodeError:
        return None
    if len(password) < MIN_PASSWORD_LENGTH or len(raw) > MAX_PASSWORD_BYTES:
        return None
    return raw


def _derive(raw, salt):
    return hashlib.scrypt(raw, salt=salt, n=N, r=R, p=P,
                          dklen=HASH_BYTES, maxmem=MAX_MEMORY)


def make_verifier(password):
    raw = password_bytes(password)
    if raw is None:
        raise ValueError("Choose a unique random password of at least 20 characters (maximum 256 UTF-8 bytes).")
    salt = secrets.token_bytes(SALT_BYTES)
    return PREFIX + salt.hex() + "$" + _derive(raw, salt).hex()


def verify_password(password, verifier):
    """Compare the derived digest in constant time; never log input/errors."""
    parts = parse_verifier(verifier)
    raw = password_bytes(password)
    if not parts or raw is None:
        return False
    try:
        salt, expected = parts
        return hmac.compare_digest(_derive(raw, salt), expected)
    except (ValueError, MemoryError, OSError):
        return False


def _fingerprint(verifier):
    return hashlib.sha256(verifier.encode("ascii")).hexdigest()


def issue_session(state, verifier, now=None):
    if parse_verifier(verifier) is None:
        raise ValueError("Private access not configured")
    t = time.time() if now is None else float(now)
    if not math.isfinite(t):
        raise ValueError("Invalid clock")
    # Non-widget, server-side session state. No password or full hash stored.
    state[AUTH_KEY] = {"fingerprint": _fingerprint(verifier), "issued": t}


def session_is_valid(state, verifier, now=None):
    if parse_verifier(verifier) is None:
        return False
    entry = state.get(AUTH_KEY)
    if not isinstance(entry, dict):
        return False
    try:
        t = time.time() if now is None else float(now)
        issued = float(entry["issued"])
        original = entry["fingerprint"]
        return (math.isfinite(t) and math.isfinite(issued)
                and 0 <= t-issued < SESSION_SECONDS and isinstance(original, str)
                and hmac.compare_digest(original, _fingerprint(verifier)))
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


class LoginLimiter:
    """Shared process-local 5-attempt/60s budget and one in-flight KDF.

    No client IP/header trust or per-visitor memory growth. Applies across
    browser sessions in this process; existing authorised sessions unaffected.
    Hosting privacy is essential against intentional denial-of-service.
    """
    def __init__(self, limit=5, window=60.0, clock=time.monotonic):
        self.limit, self.window, self.clock = limit, window, clock
        self._lock = Lock()
        self._attempts = deque()
        self._busy = False

    def attempt(self, password, verifier):
        """Return 'OK', 'DENIED' or 'RETRY'. Verification is bounded."""
        if parse_verifier(verifier) is None:
            return "DENIED"
        with self._lock:
            now = self.clock()
            while self._attempts and now-self._attempts[0] >= self.window:
                self._attempts.popleft()
            if self._busy or len(self._attempts) >= self.limit:
                return "RETRY"
            self._busy = True
            self._attempts.append(now)
        try:
            return "OK" if verify_password(password, verifier) else "DENIED"
        finally:
            with self._lock:
                self._busy = False


def clear_private_session(st):
    """Clear owner session, cached exports and in-browser Kite token only.
    Do not delete encrypted server token, stop research, or mutate database."""
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    st.query_params.clear()


def require_owner_access(st, verifier, limiter_factory):
    """Called before private modules/services and any report/backup widgets."""
    if session_is_valid(st.session_state, verifier):
        return
    # Drop previously unlocked data on expiry, verifier rotation or bad marker.
    # Also discard state from the old optional-password version.
    if AUTH_KEY in st.session_state or "mp_private_app_authorized" in st.session_state or any(
        key in st.session_state for key in ("kite_access_token","mp_research_backup","mp_v46_export","mp_saved_export","v50_export","v50_export_request")
    ):
        clear_private_session(st)
    st.title("MarketPilot V5.1.1 · Private")
    if parse_verifier(verifier) is None:
        st.warning("Private access is not configured. Contact the app owner.")
        st.stop()
        return
    with st.form("mp_owner_unlock", clear_on_submit=True):
        password = st.text_input("Owner password", type="password", max_chars=MAX_PASSWORD_BYTES)
        submitted = st.form_submit_button("Unlock MarketPilot", type="primary", use_container_width=True)
    if submitted:
        status = limiter_factory().attempt(password, verifier)
        if status == "OK":
            issue_session(st.session_state, verifier)
            st.rerun()
        elif status == "RETRY":
            st.warning("Please wait a minute before trying again.")
        else:
            st.error("Access denied.")
    st.stop()
