import json
import os
import time
from urllib import request


DEFAULT_BASE_URL = "https://saboariamariacheirosa.app.n8n.cloud/"


def _get_setting(name, default="", secrets=None):
    value = os.environ.get(name)
    if value:
        return value
    if secrets is not None:
        try:
            value = secrets.get(name)
        except Exception:
            value = None
        if value:
            return str(value)
    return default


def _load_streamlit_secrets():
    try:
        import streamlit as st

        return st.secrets
    except Exception:
        return None


def get_webhook_url(event):
    secrets = _load_streamlit_secrets()
    direct_url = _get_setting("N8N_WEBHOOK_URL", "", secrets)
    if direct_url:
        return direct_url

    base_url = _get_setting("N8N_WEBHOOK_BASE_URL", DEFAULT_BASE_URL, secrets).rstrip("/")
    path_setting = {
        "pedido_confirmado": "N8N_PEDIDO_CONFIRMADO_PATH",
        "separacao": "N8N_SEPARACAO_PATH",
        "pronta_entrega": "N8N_PRONTA_ENTREGA_PATH",
        "saiu_para_entrega": "N8N_SAIU_PARA_ENTREGA_PATH",
        "cancelado": "N8N_CANCELADO_PATH",
    }.get(event)
    path = _get_setting(path_setting, f"webhook/{event}", secrets) if path_setting else f"webhook/{event}"
    return f"{base_url}/{path.lstrip('/')}"


def send_n8n_event(event, payload):
    secrets = _load_streamlit_secrets()
    enabled = _get_setting("N8N_ENABLED", "0", secrets).strip().lower() in (
        "1", "true", "yes", "on"
    )
    if not enabled:
        return {
            "success": False,
            "status_http": None,
            "error": "N8N_ENABLED não está ativo",
        }
    timeout = float(_get_setting("N8N_TIMEOUT_SECONDS", "10", secrets))
    retries = max(0, int(_get_setting("N8N_RETRY_COUNT", "2", secrets)))
    token = _get_setting("N8N_AUTH_TOKEN", "", secrets)
    auth_header = _get_setting("N8N_AUTH_HEADER", "Authorization", secrets)

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        value = token if auth_header.lower() == "authorization" and token.lower().startswith("bearer ") else token
        if auth_header.lower() == "authorization" and not token.lower().startswith("bearer "):
            value = f"Bearer {token}"
        headers[auth_header] = value

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last_error = ""
    status_http = None
    for attempt in range(retries + 1):
        try:
            http_request = request.Request(
                get_webhook_url(event),
                data=body,
                headers=headers,
                method="POST",
            )
            with request.urlopen(http_request, timeout=timeout) as response:
                status_http = getattr(response, "status", response.getcode())
                response.read(2048)
            if 200 <= status_http < 300:
                return {"success": True, "status_http": status_http, "error": ""}
            last_error = f"Resposta HTTP {status_http}"
        except Exception as error:
            last_error = str(error)
            status_http = getattr(error, "code", None)
        if attempt < retries:
            time.sleep(min(2 ** attempt, 5))
    return {"success": False, "status_http": status_http, "error": last_error}
