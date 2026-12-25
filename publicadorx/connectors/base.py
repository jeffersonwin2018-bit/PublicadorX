"""Contrato común de los conectores y clasificación de errores.

Cada conector avisa con ctx.checkpoint(fase, **referencias) antes de cada paso:
  «upload»  nada es visible todavía; repetir es seguro.
  «commit»  la siguiente petición puede publicar. Si se corta, hay que conciliar, nunca reenviar.
"""

import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx


class Rejected(Exception):
    """El proveedor respondió que no: no se publicó."""


class Reauthorize(Rejected):
    """El permiso caducó o se retiró."""


class Retry(Exception):
    def __init__(self, message, after=60):
        super().__init__(message)
        self.after = after


class Uncertain(Exception):
    """El proveedor pudo recibirlo y no hay confirmación."""


@dataclass
class Result:
    # sent | processing | inbox | not_published | unknown
    status: str
    message: str = ""
    provider_id: str = ""
    permalink: str = ""


@dataclass
class Option:
    """Cuenta devuelta por un proveedor durante la autorización."""

    network: str
    label: str
    remote: str
    token: dict
    handle: str = ""
    avatar_url: str = ""
    scopes: list = field(default_factory=list)
    expires_at: float | None = None
    followers: int | None = None


@dataclass
class Context:
    account: dict
    client: dict
    token: dict
    save_token: object
    path: object = None
    title: str = ""
    description: str = ""
    hashtags: str = ""
    text: str = ""
    options: dict = field(default_factory=dict)
    duration: float = 0
    checkpoint: object = lambda phase, **refs: None
    media_url: object = None
    cover: object = None
    agent: bool = False


SECRETS = re.compile(
    r"(access_token|refresh_token|client_secret|code|upload_token)([\"'=:\s]+)[^\s\"'&,}]+",
    re.I,
)


def describe(response):
    """Mensaje útil del proveedor, sin tokens."""
    try:
        data = response.json()
        error = data.get("error", data) if isinstance(data, dict) else data
        if isinstance(error, dict):
            text = (
                error.get("error_user_msg")
                or error.get("message")
                or error.get("detail")
                or error.get("code")
                or ""
            )
        else:
            text = data.get("error_description") or str(error)
    except ValueError:
        text = ""
    return SECRETS.sub(r"\1\2•••", str(text))[:300]


def request(
    method, url, *, expect=(200, 201, 202, 204, 206), attempts=3, timeout=30, **kw
):
    """Petición con errores clasificados. Solo repite GET; el resto lo decide el trabajador."""
    for number in range(attempts):
        try:
            response = httpx.request(method, url, timeout=timeout, **kw)
        except httpx.HTTPError as e:
            if method == "GET" and number + 1 < attempts:
                time.sleep(0.4 * 2**number)
                continue
            raise Uncertain(
                f"Sin respuesta de {urlsplit(url).hostname} ({type(e).__name__})."
            ) from None
        if response.status_code in expect:
            return response
        if (
            method == "GET"
            and response.status_code >= 500
            and number + 1 < attempts
        ):
            time.sleep(0.4 * 2**number)
            continue
        raise classify(response)


def classify(response):
    detail, code = describe(response), response.status_code
    host = response.request.url.host if response._request else "el proveedor"
    text = f"{detail or 'Error del proveedor'} ({host}, {code})"
    if code == 429 or graph_code(response) in (4, 17, 32, 613):
        try:
            after = float(response.headers.get("retry-after", 900))
        except ValueError:
            after = 900
        return Retry("Límite de solicitudes: " + text, min(max(after, 30), 86400))
    if code == 401 or graph_code(response) in (190, 102):
        return Reauthorize("Hay que volver a autorizar la cuenta. " + text)
    if code >= 500 or code == 408:
        return Uncertain(text)
    return Rejected(text)


def graph_code(response):
    try:
        error = response.json().get("error")
        return error.get("code") if isinstance(error, dict) else None
    except (ValueError, AttributeError):
        return None


def bearer(token):
    return {"Authorization": "Bearer " + token}


def checked_upload(url, allowed):
    """La URL de carga viene del proveedor: solo se acepta en sus dominios y por https."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (
        parts.scheme != "https"
        or not any(
            host == a or (a.startswith(".") and host.endswith(a)) for a in allowed
        )
        or parts.port not in (None, 443)
        or parts.username is not None
    ):
        raise Rejected("El proveedor devolvió un destino de carga desconocido.")
    return url


class Connector:
    provider = ""
    networks = ()
    pkce = False

    def authorize(self, client, state, verifier, redirect):
        raise NotImplementedError

    def exchange(self, client, code, verifier, redirect):
        """Devuelve grupos de Option entre los que elige el propietario."""
        raise NotImplementedError

    def profile(self, ctx):
        """Option con la identidad actual. Debe consultar la API."""
        raise NotImplementedError

    def publish(self, ctx):
        raise NotImplementedError

    def reconcile(self, ctx, refs):
        return Result("unknown", "Comprueba esta red manualmente.")

    def metrics(self, ctx, provider_id):
        return {}

    def revoke(self, ctx):
        """Retira el permiso en el proveedor cuando su API lo permite."""
