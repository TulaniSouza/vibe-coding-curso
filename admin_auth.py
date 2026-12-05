import hashlib
import hmac
import json
import os
from pathlib import Path
import time

import streamlit as st


AUTH_FILE = Path(__file__).resolve().parent / ".streamlit" / "admin_credentials.json"
PBKDF2_ITERATIONS = 600_000
SESSION_TIMEOUT_SECONDS = 15 * 60
MAX_ATTEMPTS = 5
LOCKOUT_SECONDS = 5 * 60


def _credentials():
    salt = os.environ.get("SABOARIA_ADMIN_SALT")
    password_hash = os.environ.get("SABOARIA_ADMIN_HASH")
    if salt and password_hash:
        return salt, password_hash
    try:
        credentials = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    salt = credentials.get("salt")
    password_hash = credentials.get("password_hash")
    if not isinstance(salt, str) or not isinstance(password_hash, str):
        return None
    return salt, password_hash


def _matches_password(password):
    credentials = _credentials()
    if not credentials:
        return False
    salt, expected_hash = credentials
    actual_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), PBKDF2_ITERATIONS
    ).hex()
    return hmac.compare_digest(actual_hash, expected_hash)


def require_admin():
    now = time.time()
    if st.session_state.get("admin_authenticated"):
        last_activity = st.session_state.get("admin_last_activity", 0)
        if now - last_activity < SESSION_TIMEOUT_SECONDS:
            st.session_state.admin_last_activity = now
            return True
        st.session_state.admin_authenticated = False
        st.warning("Sua sessão expirou. Entre novamente.")

    if not _credentials():
        st.error("O acesso administrativo ainda não foi configurado.")
        st.code("python setup_admin.py", language="bash")
        return False

    locked_until = st.session_state.get("admin_locked_until", 0)
    if now < locked_until:
        remaining = int(locked_until - now)
        st.error(f"Acesso temporariamente bloqueado. Tente novamente em {remaining} s.")
        return False

    with st.form("admin_login"):
        password = st.text_input("Senha administrativa", type="password")
        submitted = st.form_submit_button("Entrar")

    if not submitted:
        return False

    if _matches_password(password):
        st.session_state.admin_authenticated = True
        st.session_state.admin_last_activity = now
        st.session_state.admin_failed_attempts = 0
        st.rerun()

    failed_attempts = st.session_state.get("admin_failed_attempts", 0) + 1
    st.session_state.admin_failed_attempts = failed_attempts
    if failed_attempts >= MAX_ATTEMPTS:
        st.session_state.admin_locked_until = now + LOCKOUT_SECONDS
        st.session_state.admin_failed_attempts = 0
        st.error("Muitas tentativas. O acesso foi bloqueado por cinco minutos.")
    else:
        st.error("Senha incorreta.")
    return False


def logout_admin():
    for key in (
        "admin_authenticated",
        "admin_last_activity",
        "admin_failed_attempts",
        "admin_locked_until",
    ):
        st.session_state.pop(key, None)
