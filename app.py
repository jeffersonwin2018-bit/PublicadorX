import hashlib
import logging
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import Body, FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

import core
import social
import youtube
from bridge import brand_for, mcp

logging.getLogger("httpx").setLevel(logging.WARNING)
web = Path(__file__).parent / "web"
transport = mcp.streamable_http_app()
sessions = {}


@asynccontextmanager
async def lifespan(app):
    core.init()
    async with mcp.session_manager.run():
        yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    # Meta exempts localhost in development. Only the loopback IP hosts the
    # owner session. Forward the callback there before checking state and cookie.
    if (
        request.method == "GET"
        and path == "/oauth/meta"
        and request.headers.get("host") == "localhost:8765"
    ):
        return RedirectResponse(
            "http://127.0.0.1:8765/oauth/meta?" + request.url.query,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
    if path.startswith("/mcp"):
        if not brand_for(request.headers.get("authorization", "")):
            return JSONResponse({"detail": "Clave MCP inválida."}, 401)
    else:
        if request.method != "GET" and request.headers.get("x-px") != "studio":
            return JSONResponse({"detail": "Origen inválido."}, 403)
        if (
            path.startswith(("/api/", "/oauth/"))
            and path != "/api/login"
            and sessions.get(request.cookies.get("px"), 0) < time.time()
        ):
            return JSONResponse({"detail": "Inicia sesión."}, 401)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; frame-ancestors 'none'; object-src 'none'"
    )
    return response


app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
)
app.mount("/mcp", transport)
app.mount("/web", StaticFiles(directory=web))


@app.get("/")
def index():
    return FileResponse(web / "index.html")


@app.get("/session")
def session(request: Request):
    with core.db() as c:
        return {
            "new": not c.execute("SELECT 1 FROM owner").fetchone(),
            "logged": sessions.get(request.cookies.get("px"), 0) > time.time(),
        }


@app.post("/api/login")
def login(password: str = Body(embed=True, min_length=12, max_length=256)):
    with core.db() as c:
        c.execute("BEGIN IMMEDIATE")
        owner = c.execute("SELECT * FROM owner").fetchone()
        salt = owner["salt"] if owner else secrets.token_bytes(16)
        key = hashlib.scrypt(
            password.encode(), salt=salt, n=2**15, r=8, p=2, maxmem=64 * 1024**2
        )
        if not owner:
            c.execute("INSERT INTO owner VALUES(1,?,?)", (salt, key))
        elif not secrets.compare_digest(owner["password"], key):
            raise HTTPException(401, "Contraseña incorrecta.")
    sid = secrets.token_urlsafe(32)
    sessions[sid] = time.time() + 43200
    response = JSONResponse({"ok": True})
    response.set_cookie("px", sid, httponly=True, samesite="lax", max_age=43200)
    return response


@app.post("/api/logout")
def logout(request: Request):
    sessions.pop(request.cookies.get("px"), None)
    response = JSONResponse({"ok": True})
    response.delete_cookie("px")
    return response


@app.get("/api/brands")
def brands():
    with core.db() as c:
        return {
            "brands": [
                dict(r)
                for r in c.execute("""SELECT b.id,b.name,b.purpose,b.priority,
                    g.brand IS NOT NULL AS youtube,
                    EXISTS(SELECT 1 FROM social_clients s WHERE s.brand=b.id AND s.provider='meta') AS meta,
                    EXISTS(SELECT 1 FROM social_clients s WHERE s.brand=b.id AND s.provider='tiktok') AS tiktok,
                    (SELECT count(*) FROM accounts a WHERE a.brand=b.id AND a.token IS NOT NULL) AS linked
                    FROM brands b LEFT JOIN google_clients g ON b.id=g.brand ORDER BY b.id""")
            ],
            "networks": core.NETWORKS,
            "meta_public": core.meta_public(),
        }


@app.post("/api/brands")
def create(name: str = Body(), purpose: str = Body("", max_length=160)):
    with core.db() as c:
        try:
            return c.execute(
                "INSERT INTO brands(name,purpose) VALUES(?,?)",
                (core.clean(name, 60), purpose.strip()),
            ).lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Ya existe esa marca.")


@app.get("/api/{brand}/state")
def state(brand: int):
    return core.state(brand)


@app.post("/api/{brand}/key")
def rotate(brand: int, revoke: bool = Body(embed=True)):
    key = None if revoke else secrets.token_urlsafe(40)
    with core.db() as c:
        if not c.execute(
            "UPDATE brands SET digest=? WHERE id=?",
            (core.digest(key) if key else None, brand),
        ).rowcount:
            raise HTTPException(404)
    return key


@app.post("/api/{brand}/demo")
def demo(brand: int, network: str = Body(), label: str = Body()):
    core.add_account(brand, network, label)


@app.post("/api/{brand}/google-client")
def google_setup(brand: int, file: UploadFile):
    raw = file.file.read(32769)
    if len(raw) > 32768:
        raise HTTPException(413, "El archivo supera los 32 KiB.")
    try:
        client = youtube.parse_client(raw)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    core.set_google_client(brand, client)
    return {"configured": True}


@app.post("/api/{brand}/youtube")
def connect(brand: int, request: Request):
    return start_oauth(brand, "youtube", request)


@app.post("/api/{brand}/verify/{account}")
def verify(brand: int, account: int):
    return core.verify_account(brand, account)


@app.post("/api/{brand}/reuse/{provider}")
def reuse(brand: int, provider: str, source: int = Body(embed=True)):
    # Copy only the app registration, never an account, token or approval.
    if provider == "youtube":
        client = core.google_client(source)
        if client:
            core.set_google_client(brand, client)
    else:
        client = core.social_client(source, provider)
        if client:
            core.set_social_client(brand, provider, **client)
    if not client:
        raise HTTPException(404, "Configura primero la aplicación de origen.")
    return {"configured": True}


# Temporary grants are bound to a single owner's session and never returned to MCP.
pending = {}
choices = {}


def expire_grants():
    for store in (pending, choices):
        for key, row in list(store.items()):
            if row["expires"] < time.time():
                store.pop(key, None)


@app.post("/api/{brand}/social/{provider}/client")
def configure_social(
    brand: int,
    provider: str,
    key: str = Body(),
    secret: str = Body(),
    config_id: str = Body("", max_length=100),
):
    core.set_social_client(brand, provider, key, secret, config_id)
    return {"configured": True}


@app.post("/api/{brand}/social/{provider}/connect")
def social_start(brand: int, provider: str, request: Request):
    if provider not in social.SCOPES:
        raise HTTPException(404)
    return start_oauth(brand, provider, request)


def start_oauth(brand, provider, request):
    expire_grants()
    client = (
        core.google_client(brand)
        if provider == "youtube"
        else core.social_client(brand, provider)
    )
    if not client or request.headers["host"] != "127.0.0.1:8765":
        raise HTTPException(422, "Configura el cliente y usa 127.0.0.1:8765.")
    nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    pending[nonce] = {
        "sid": request.cookies["px"],
        "brand": brand,
        "provider": provider,
        "expires": time.time() + 600,
        "client": client,
        "verifier": verifier,
    }
    if provider == "youtube":
        return youtube.authorize(nonce, verifier, client)
    return social.authorize(provider, client, nonce, verifier)


@app.get("/oauth/{provider}")
def social_callback(provider: str, request: Request, state: str, code: str = ""):
    expire_grants()
    if provider == "callback":
        provider = "youtube"
    elif provider not in social.SCOPES:
        raise HTTPException(404)
    grant = pending.pop(state, None)
    if (
        not grant
        or grant["sid"] != request.cookies["px"]
        or provider != grant["provider"]
        or not code
    ):
        raise HTTPException(400, "Autorización inválida, cancelada o caducada.")
    brand = grant["brand"]
    try:
        if provider == "youtube":
            remote, label, refresh = youtube.exchange(
                code, grant["verifier"], grant["client"]
            )
            options = [[("YouTube", label, remote, refresh)]]
        elif provider == "meta":
            options = social.meta_options(grant["client"], code)
        else:
            options = social.tiktok_options(grant["client"], code, grant["verifier"])
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        raise HTTPException(
            502,
            "No se pudo consultar la cuenta. Revisa la aplicación, los permisos y la URL de retorno.",
        ) from None
    if not options:
        raise HTTPException(
            422,
            "No encontramos una Página con Instagram profesional vinculado y permisos suficientes.",
        )
    ticket = secrets.token_urlsafe(32)
    choices[ticket] = {**grant, "expires": time.time() + 300, "options": options}
    return RedirectResponse(f"/?brand={brand}#accounts/{ticket}")


@app.post("/api/{brand}/selection")
def selection(
    brand: int, request: Request, ticket: str = Body(), index: int | None = Body(None)
):
    expire_grants()
    grant = choices.get(ticket)
    if not grant or grant["brand"] != brand or grant["sid"] != request.cookies["px"]:
        raise HTTPException(404, "Selección no disponible. Vuelve a autorizar.")
    if index is None:
        return [
            [{"network": n, "label": l, "remote": r} for n, l, r, _ in group]
            for group in grant["options"]
        ]
    if not 0 <= index < len(grant["options"]) or not choices.pop(ticket, None):
        raise HTTPException(409, "Selección inválida.")
    core.add_accounts(
        brand, grant["options"][index], grant["provider"], grant["client"]
    )
    return {"linked": True}


@app.post("/api/{brand}/videos")
def upload(brand: int, file: UploadFile):
    return core.ingest(brand, file.filename or "Video", file.file)


@app.get("/api/{brand}/videos/{video}")
def video_file(brand: int, video: str):
    return FileResponse(core.video_path(brand, video), media_type="video/mp4")


@app.post("/api/{brand}/draft")
def draft(
    brand: int,
    video: str = Body(),
    account: int = Body(),
    title: str = Body(),
    description: str = Body(),
    revision: int = Body(),
):
    return core.draft(brand, video, account, title, description, revision)


@app.post("/api/{brand}/approval")
def approval(
    brand: int, post: int = Body(), revision: int = Body(), approve: bool = Body()
):
    core.approval(brand, post, revision, approve)


@app.post("/api/{brand}/publish")
def publish(brand: int, post: int = Body(), revision: int = Body()):
    return core.publish(brand, post, revision)
