"""Autorización OAuth 2.1 para asistentes remotos (ChatGPT, Claude).

Solo existe cuando PX_PUBLIC_URL está definido. El propietario inicia sesión y elige qué sistema y
qué permisos entrega: el asistente nunca elige por sí mismo ni ve otros sistemas.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Body, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from .config import settings
from .db import db
from .keys import ACCESS, REFRESH, SCOPES, clean_scopes
from .security import Throttle, audit, client_ip, digest

router = APIRouter()
# Destinos de retorno admitidos. Evita que un tercero registre un cliente que robe el código.
TRUSTED = {"chatgpt.com", "claude.ai", "claude.com"} | {
    h.strip()
    for h in os.environ.get("PX_OAUTH_REDIRECT_HOSTS", "").split(",")
    if h.strip()
}
registrations, tokens = Throttle(20, 3600), Throttle(60, 300)
waiting = {}


def enabled():
    if not settings.public_url:
        raise HTTPException(404, "Disponible solo con PX_PUBLIC_URL configurado.")


def resource():
    return settings.public_url + "/mcp"


def allowed_redirect(uri):
    parts = urlsplit(uri)
    if parts.fragment or parts.username:
        return False
    if parts.scheme == "https":
        return parts.hostname in TRUSTED and parts.port in (None, 443)
    # RFC 8252: los clientes locales usan un puerto efímero en loopback.
    return parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost")


def same_redirect(registered, uri):
    if uri in registered:
        return True
    a = urlsplit(uri)
    return a.scheme == "http" and any(
        (b := urlsplit(r)).scheme == "http"
        and (b.hostname, b.path) == (a.hostname, a.path)
        for r in registered
    )


def challenge():
    """Cabecera que indica a un cliente MCP dónde autorizarse."""
    if not settings.public_url:
        return "Bearer"
    return f'Bearer resource_metadata="{settings.public_url}/.well-known/oauth-protected-resource/mcp"'


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
def protected_resource():
    enabled()
    return {
        "resource": resource(),
        "authorization_servers": [settings.public_url],
        "scopes_supported": [*SCOPES, "offline_access"],
        "bearer_methods_supported": ["header"],
    }


@router.get("/.well-known/oauth-authorization-server")
def metadata():
    enabled()
    base = settings.public_url
    return {
        "issuer": base,
        "authorization_endpoint": base + "/authorize",
        "token_endpoint": base + "/token",
        "registration_endpoint": base + "/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": [*SCOPES, "offline_access"],
        "authorization_response_iss_parameter_supported": True,
    }


@router.post("/register")
def register(request: Request, data: dict = Body()):
    enabled()
    registrations.check(client_ip(request))
    registrations.hit(client_ip(request))
    uris = data.get("redirect_uris")
    if (
        not isinstance(uris, list)
        or not 0 < len(uris) <= 10
        or not all(isinstance(u, str) and allowed_redirect(u) for u in uris)
    ):
        return JSONResponse(
            {
                "error": "invalid_redirect_uri",
                "error_description": "Destino de retorno no admitido.",
            },
            400,
        )
    cid = "px-" + secrets.token_urlsafe(18)
    name = str(data.get("client_name") or "Asistente")[:60]
    with db(write=True) as c:
        # Limpia registros que nunca se usaron.
        c.execute(
            "DELETE FROM oauth_clients WHERE created_at<? AND id NOT IN (SELECT client FROM mcp_keys WHERE client IS NOT NULL)",
            (time.time() - 7 * 86400,),
        )
        c.execute(
            "INSERT INTO oauth_clients VALUES(?,?,?,?)",
            (cid, name, json.dumps(uris), time.time()),
        )
    return JSONResponse(
        {
            "client_id": cid,
            "client_id_issued_at": int(time.time()),
            "client_name": name,
            "redirect_uris": uris,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        },
        201,
    )


@router.get("/authorize")
def authorize(
    client_id: str = "",
    redirect_uri: str = "",
    response_type: str = "",
    code_challenge: str = "",
    code_challenge_method: str = "",
    state: str = "",
    scope: str = "",
    resource: str = "",
):
    enabled()
    with db() as c:
        client = c.execute(
            "SELECT * FROM oauth_clients WHERE id=?", (client_id,)
        ).fetchone()
    # Sin cliente y retorno válidos no se redirige a ninguna parte.
    if not client or not same_redirect(json.loads(client["redirects"]), redirect_uri):
        raise HTTPException(400, "Cliente o destino de retorno desconocido.")
    wrong = (
        response_type != "code"
        or code_challenge_method != "S256"
        or not 43 <= len(code_challenge) <= 128
        or len(state) > 2000
        or (resource and resource.rstrip("/") != settings.public_url + "/mcp")
    )
    if wrong:
        query = {
            "error": "invalid_request",
            "state": state,
            "iss": settings.public_url,
        }
        return RedirectResponse(back(redirect_uri, query), 302)
    for key, row in list(waiting.items()):
        if row["expires"] < time.time():
            waiting.pop(key, None)
    if len(waiting) > 200:
        raise HTTPException(429, "Demasiadas solicitudes pendientes.")
    ticket = secrets.token_urlsafe(24)
    waiting[ticket] = {
        "client": client_id,
        "name": client["name"],
        "redirect": redirect_uri,
        "challenge": code_challenge,
        "state": state,
        "scopes": [s for s in scope.split() if s in SCOPES],
        "expires": time.time() + 600,
    }
    return RedirectResponse(f"/#autorizar/{ticket}", 302)


def back(uri, query):
    return uri + ("&" if "?" in uri else "?") + urlencode(query)


@router.get("/api/oauth/{ticket}")
def request_detail(ticket: str):
    row = waiting.get(ticket)
    if not row or row["expires"] < time.time():
        raise HTTPException(404, "La solicitud caducó. Vuelve a conectarte.")
    return {
        "name": row["name"],
        "host": urlsplit(row["redirect"]).hostname,
        "scopes": row["scopes"] or list(SCOPES),
        "all_scopes": SCOPES,
    }


@router.post("/api/oauth/{ticket}")
def consent(
    ticket: str,
    allow: bool = Body(),
    brand: int = Body(0),
    scopes: list[str] = Body([]),
):
    row = waiting.get(ticket)
    if not row or row["expires"] < time.time():
        raise HTTPException(404, "La solicitud caducó. Vuelve a conectarte.")
    query = {"state": row["state"], "iss": settings.public_url}
    if allow:
        granted = clean_scopes(scopes)
        code = secrets.token_urlsafe(40)
        with db(write=True) as c:
            if not c.execute(
                "SELECT 1 FROM brands WHERE id=? AND archived=0", (brand,)
            ).fetchone():
                raise HTTPException(422, "Elige un sistema.")
            c.execute(
                "INSERT INTO oauth_codes VALUES(?,?,?,?,?,?,?,?)",
                (
                    digest(code),
                    row["client"],
                    row["redirect"],
                    row["challenge"],
                    resource(),
                    brand,
                    json.dumps(granted),
                    time.time() + 120,
                ),
            )
            audit("owner", "mcp.autorizar", brand, row["name"], ", ".join(granted), c=c)
        query["code"] = code
    else:
        query["error"] = "access_denied"
    waiting.pop(ticket, None)
    return {"redirect": back(row["redirect"], query)}


def failure(error, status=400):
    return JSONResponse(
        {"error": error}, status, headers={"Cache-Control": "no-store"}
    )


@router.post("/token")
def token(
    request: Request,
    grant_type: str = Form(""),
    client_id: str = Form(""),
    code: str = Form(""),
    redirect_uri: str = Form(""),
    code_verifier: str = Form(""),
    refresh_token: str = Form(""),
):
    enabled()
    tokens.check(client_ip(request))
    now = time.time()
    access, refresh = secrets.token_urlsafe(40), secrets.token_urlsafe(40)
    # Un código o un refresh solo se pueden usar una vez: lectura y consumo van en la misma transacción.
    with db(write=True) as c:
        if grant_type == "authorization_code":
            row = c.execute(
                "DELETE FROM oauth_codes WHERE digest=? RETURNING *", (digest(code),)
            ).fetchone()
            hashed = base64.urlsafe_b64encode(
                hashlib.sha256(code_verifier.encode()).digest()
            ).rstrip(b"=")
            if (
                not row
                or row["expires"] < now
                or row["client"] != client_id
                or row["redirect"] != redirect_uri
                or not hmac.compare_digest(hashed, row["challenge"].encode())
            ):
                tokens.hit(client_ip(request))
                return failure("invalid_grant")
            name = c.execute(
                "SELECT name FROM oauth_clients WHERE id=?", (client_id,)
            ).fetchone()["name"]
            scopes = json.loads(row["scopes"])
            c.execute(
                """INSERT INTO mcp_keys(brand,name,digest,scopes,kind,client,refresh,created_at,expires_at,refresh_expires)
                VALUES(?,?,?,?,'oauth',?,?,?,?,?)""",
                (
                    row["brand"],
                    name,
                    digest(access),
                    row["scopes"],
                    client_id,
                    digest(refresh),
                    now,
                    now + ACCESS,
                    now + REFRESH,
                ),
            )
        elif grant_type == "refresh_token":
            row = c.execute(
                """UPDATE mcp_keys SET digest=?,refresh=?,expires_at=?,refresh_expires=? WHERE refresh=? AND client=?
                AND revoked_at IS NULL AND refresh_expires>? RETURNING scopes""",
                (
                    digest(access),
                    digest(refresh),
                    now + ACCESS,
                    now + REFRESH,
                    digest(refresh_token),
                    client_id,
                    now,
                ),
            ).fetchone()
            if not row:
                tokens.hit(client_ip(request))
                return failure("invalid_grant")
            scopes = json.loads(row["scopes"])
        else:
            return failure("unsupported_grant_type")
    return JSONResponse(
        {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": ACCESS,
            "refresh_token": refresh,
            "scope": " ".join(scopes),
        },
        headers={"Cache-Control": "no-store"},
    )
