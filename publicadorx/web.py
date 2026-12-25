"""API web del propietario, retornos OAuth y archivos. El MCP se monta en /mcp."""

import hmac
import logging
import mimetypes
import secrets
import shutil
import time
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import (
    __version__,
    ai,
    analysis,
    authserver,
    backup,
    copywriter,
    insights,
    jobs,
    keys,
    media,
    platforms,
    posts,
    security,
    systems,
)
from .config import BASE, settings
from .connectors import CONNECTORS
from .connectors.base import Reauthorize, Rejected, Retry, Uncertain
from .connectors.youtube import parse_client
from .db import MAIN_NETWORKS, NETWORKS, db, init, one, rows
from .mcp_server import after_upload, mcp, prepare
from .security import Throttle, client_ip, logged

for name in ("httpx", "httpx2", "mcp"):  # Registran URL y parámetros en INFO.
    logging.getLogger(name).setLevel(logging.WARNING)
WEB = BASE / "web"
transport = mcp.streamable_http_app()
denied = Throttle(30, 300)
worker = None
CSP = (
    "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
    "base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'"
)


@asynccontextmanager
async def lifespan(app):
    global worker
    init()
    if settings.worker:
        worker = jobs.Worker()
        worker.start()
    async with mcp.session_manager.run():
        yield
    if worker:
        worker.stop()
        worker = None


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def refuse(detail, status, **headers):
    return JSONResponse({"detail": detail}, status, headers=headers)


# Rutas que no usan la sesión del propietario; cada una valida lo suyo.
OPEN = ("/register", "/token")


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    if (
        request.method == "GET"
        and path in ("/oauth/meta", "/oauth/threads")
        and not settings.public_url
        and request.headers.get("host") == f"localhost:{settings.port}"
    ):
        # Meta solo exime a localhost en desarrollo. La sesión vive en 127.0.0.1.
        return RedirectResponse(
            f"{settings.base_url}{path}?{request.url.query}",
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
    if path == "/mcp" or path.startswith("/mcp/"):
        if path == "/mcp":
            # Los asistentes remotos usan la URL sin barra final; evita una redirección que pierde la cabecera.
            request.scope["path"] = "/mcp/"
        ip = client_ip(request)
        if not keys.authenticate(request.headers.get("authorization")):
            try:
                denied.check(ip)
            except HTTPException as e:
                return refuse(e.detail, 429)
            if request.headers.get("authorization"):
                denied.hit(ip)
            return refuse(
                "Clave MCP inválida.", 401, **{"WWW-Authenticate": authserver.challenge()}
            )
    else:
        if request.method not in ("GET", "HEAD") and path not in OPEN:
            origin = request.headers.get("origin")
            if request.headers.get("x-px") != "studio" or (
                origin and urlsplit(origin).netloc != request.headers.get("host")
            ):
                return refuse("Origen inválido.", 403)
        if (
            path.startswith(("/api/", "/oauth/"))
            and path != "/api/login"
            and not logged(request.cookies.get("px"))
        ):
            return refuse("Inicia sesión.", 401)
    response = await call_next(request)
    if path.startswith("/web/"):
        response.headers["Cache-Control"] = "no-cache"
    else:
        response.headers.setdefault("Cache-Control", "no-store")
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = CSP
    if settings.secure:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.hosts)
app.include_router(authserver.router)
app.mount("/mcp", transport)
app.mount("/web", StaticFiles(directory=WEB))


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


@app.get("/health")
def health():
    """Vigilancia básica: base accesible, espacio en disco y trabajador vivo."""
    try:
        with db() as c:
            c.execute("SELECT 1 FROM brands LIMIT 1").fetchone()
        database = True
    except Exception:
        database = False
    working = worker is None or worker.healthy()
    space = shutil.disk_usage(settings.root).free > 500 * 1024**2
    ok = database and working and space
    return JSONResponse(
        {"ok": ok, "database": database, "worker": working, "disk": space},
        200 if ok else 503,
    )


# ----------------------------------------------------------------- acceso


@app.get("/session")
def session(request: Request):
    with db() as c:
        new = not c.execute("SELECT 1 FROM owner").fetchone()
    return {
        "new": new,
        "setup": new and bool(settings.setup_token or settings.public_url),
        "logged": logged(request.cookies.get("px")),
    }


@app.post("/api/login")
def login(
    request: Request,
    password: str = Body(min_length=12, max_length=256),
    setup: str = Body("", max_length=200),
):
    sid = security.login(
        password, client_ip(request), request.headers.get("user-agent", ""), setup
    )
    response = JSONResponse({"ok": True})
    response.set_cookie(
        "px",
        sid,
        httponly=True,
        samesite="lax",
        secure=settings.secure,
        max_age=security.SESSION,
    )
    return response


@app.post("/api/logout")
def logout(request: Request):
    security.logout(request.cookies.get("px"))
    response = JSONResponse({"ok": True})
    response.delete_cookie("px")
    return response


@app.post("/api/password")
def password(
    request: Request,
    current: str = Body(max_length=256),
    new: str = Body(min_length=12, max_length=256),
):
    security.logins.check("clave")
    try:
        security.change_password(current, new, request.cookies["px"])
    except HTTPException:
        security.logins.hit("clave")
        raise
    return {"ok": True}


# --------------------------------------------------------------- sistemas


@app.get("/api/brands")
def brands():
    items = systems.listing()
    return {
        "brands": [b for b in items if not b["archived"]],
        "archived": [b for b in items if b["archived"]],
        "networks": NETWORKS,
        "main_networks": MAIN_NETWORKS,
        "platforms": platforms.PLATFORMS,
        "recipes": media.RECIPES,
        "meta_public": systems.meta_public(),
        "scopes": keys.SCOPES,
        "actions": {
            k: v for k, v in ACTIONS.items() if k in copywriter.TONES
        },
        "base_url": settings.base_url,
        "public": bool(settings.public_url),
        "redirects": {p: settings.redirect(p) for p in CONNECTORS},
        "max_upload": settings.max_upload,
        "version": __version__,
    }


ACTIONS = {
    "title": "Regenerar título",
    "description": "Regenerar descripción",
    "hook": "Mejorar gancho",
    "commercial": "Más comercial",
    "natural": "Más natural",
    "shorter": "Más corto",
    "tone": "Cambiar tono",
    "cta": "Añadir llamada a la acción",
    "seo": "Optimizar para búsqueda",
}


@app.post("/api/brands")
def create(name: str = Body(), purpose: str = Body("", max_length=160)):
    return systems.create(name, purpose)


class SystemUpdate(BaseModel):
    name: str | None = None
    purpose: str | None = None
    profile: dict | None = None
    automation: dict | None = None


@app.patch("/api/{brand}")
def update(brand: int, data: SystemUpdate):
    systems.update(brand, **data.model_dump())
    return systems.get(brand)


@app.post("/api/{brand}/timezone")
def timezone(brand: int, zone: str = Body(embed=True)):
    """La primera visita fija la zona del navegador si el sistema no tiene una."""
    profile = systems.get(brand)["profile"]
    if not profile.get("timezone"):
        systems.update(brand, profile={**profile, "timezone": zone})
    return {"ok": True}


@app.post("/api/{brand}/archive")
def archive(brand: int, archived: bool = Body(embed=True)):
    systems.archive(brand, archived)
    return {"ok": True}


@app.post("/api/{brand}/logo")
def logo_upload(brand: int, file: UploadFile):
    systems.set_logo(brand, file.file)
    return {"ok": True}


@app.get("/api/{brand}/logo")
def logo(brand: int):
    return FileResponse(systems.picture("brands", brand))


@app.get("/api/{brand}/state")
def state(brand: int):
    """Todo lo que necesita la interfaz para un sistema. Nunca incluye tokens."""
    info = systems.get(brand)
    with db() as c:
        unread = c.execute(
            "SELECT count(*) FROM notifications WHERE seen=0 AND (brand=? OR brand IS NULL)",
            (brand,),
        ).fetchone()[0]
    return {
        **info,
        "networks": MAIN_NETWORKS,
        "accounts": systems.accounts(brand),
        "videos": media.library(brand),
        "posts": posts.listing(brand),
        "jobs": jobs.active(brand),
        "unread": unread,
        "clients": {p: client_summary(brand, p) for p in CONNECTORS},
        "ai_ready": bool(ai.provider_of(brand)),
        "worker": worker is None or worker.healthy(),
    }


def client_summary(brand, provider):
    client = systems.client_of(brand, provider)
    if not client:
        return None
    return {
        "id": client.get("client_id") or client.get("key"),
        "direct": bool(client.get("direct")),
        "metrics": bool(client.get("metrics")),
    }


@app.get("/api/{brand}/notifications")
def notifications(brand: int):
    with db() as c:
        return rows(
            c,
            "SELECT id,level,title,body,link,at,seen FROM notifications WHERE brand=? OR brand IS NULL ORDER BY id DESC LIMIT 60",
            brand,
        )


@app.post("/api/{brand}/notifications")
def notifications_seen(brand: int):
    with db(write=True) as c:
        c.execute(
            "UPDATE notifications SET seen=1 WHERE seen=0 AND (brand=? OR brand IS NULL)",
            (brand,),
        )
    return {"ok": True}


@app.get("/api/{brand}/audit")
def audit_log(brand: int):
    with db() as c:
        return rows(
            c,
            "SELECT id,at,actor,action,target,detail FROM audit WHERE brand=? ORDER BY id DESC LIMIT 200",
            brand,
        )


# ---------------------------------------------------------------- cuentas


@app.post("/api/{brand}/demo")
def demo(brand: int, network: str = Body(), label: str = Body()):
    systems.add_demo(brand, network, label)
    return {"ok": True}


@app.post("/api/{brand}/google-client")
def google_setup(brand: int, file: UploadFile, agent: bool = False, metrics: bool = False):
    raw = file.file.read(32769)
    if len(raw) > 32768:
        raise HTTPException(413, "El archivo supera los 32 KiB.")
    return google_client(brand, raw, agent, metrics)


def google_client(brand, raw, agent, metrics):
    try:
        client = parse_client(raw)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    if metrics and not agent:
        client["metrics"] = True
    systems.set_client(brand, "youtube_agent" if agent else "youtube", client)
    return {"configured": True}


@app.post("/api/{brand}/google-keys")
def google_keys(
    brand: int,
    client_id: str = Body(max_length=200),
    client_secret: str = Body(max_length=300),
    agent: bool = Body(False),
    metrics: bool = Body(False),
):
    import json

    kind = "web" if settings.public_url else "installed"
    data = {"client_id": client_id.strip(), "client_secret": client_secret.strip()}
    return google_client(brand, json.dumps({kind: data}).encode(), agent, metrics)


@app.post("/api/{brand}/social/{provider}/client")
def configure_social(
    brand: int,
    provider: str,
    key: str = Body(),
    secret: str = Body(),
    config_id: str = Body("", max_length=100),
    direct: bool = Body(False),
    metrics: bool = Body(False),
):
    systems.set_social_client(brand, provider, key, secret, config_id, direct, metrics)
    return {"configured": True}


@app.post("/api/{brand}/reuse/{provider}")
def reuse(brand: int, provider: str, source: int = Body(embed=True)):
    systems.reuse_client(brand, provider, source)
    return {"configured": True}


@app.post("/api/{brand}/verify/{account}")
def verify(brand: int, account: int):
    return systems.verify(brand, account)


@app.delete("/api/{brand}/accounts/{account}")
def unlink(brand: int, account: int):
    return systems.unlink(brand, account)


@app.get("/api/{brand}/accounts/{account}/avatar")
def avatar(brand: int, account: int):
    return FileResponse(systems.picture("accounts", brand, account))


@app.get("/api/{brand}/accounts/{account}/creator")
def creator(brand: int, account: int):
    """TikTok exige consultar y mostrar estas opciones justo antes de publicar de forma directa."""
    with db() as c:
        network = one(
            c, "SELECT network FROM accounts WHERE brand=? AND id=?", brand, account
        )["network"]
    if network != "TikTok":
        raise HTTPException(422, "Solo TikTok usa estas opciones.")
    with systems.account_locks[account]:
        try:
            connector, ctx = systems.context(brand, account)
            return connector.creator(ctx)
        except (Rejected, Retry, Uncertain) as e:
            raise HTTPException(502, str(e)) from None


# Permisos temporales ligados a la sesión que los inició. Nunca llegan al MCP.
pending, choices = {}, {}


def expire_grants():
    for store in (pending, choices):
        for key, row in list(store.items()):
            if row["expires"] < time.time():
                store.pop(key, None)


@app.post("/api/{brand}/connect/{provider}")
def connect(brand: int, provider: str, request: Request):
    expire_grants()
    if provider not in CONNECTORS:
        raise HTTPException(404, "Proveedor desconocido.")
    client = systems.client_of(brand, provider)
    if not client:
        raise HTTPException(422, "Configura primero la aplicación de este sistema.")
    if request.headers["host"] != urlsplit(settings.base_url).netloc:
        raise HTTPException(
            422, f"Abre el estudio en {settings.base_url} para vincular cuentas."
        )
    nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    pending[nonce] = {
        "sid": security.digest(request.cookies["px"]),
        "brand": brand,
        "provider": provider,
        "expires": time.time() + 600,
        "client": client,
        "verifier": verifier,
        "redirect": settings.redirect(provider),
    }
    return CONNECTORS[provider].authorize(
        client, nonce, verifier, settings.redirect(provider)
    )


def own(grant, request):
    return hmac.compare_digest(grant["sid"], security.digest(request.cookies["px"]))


@app.get("/oauth/{provider}")
def callback(provider: str, request: Request, state: str = "", code: str = ""):
    expire_grants()
    grant = pending.pop(state, None)
    names = ("youtube", "youtube_agent") if provider == "callback" else (provider,)
    if not grant or not own(grant, request) or grant["provider"] not in names or not code:
        raise HTTPException(400, "Autorización inválida, cancelada o caducada.")
    try:
        groups = CONNECTORS[grant["provider"]].exchange(
            grant["client"], code, grant["verifier"], grant["redirect"]
        )
    except (Rejected, Reauthorize) as e:
        raise HTTPException(422, str(e)) from None
    except (Retry, Uncertain, ValueError, TypeError, KeyError, IndexError):
        raise HTTPException(
            502,
            "No se pudo consultar la cuenta. Revisa la aplicación, los permisos y la URL de retorno.",
        ) from None
    if not groups:
        raise HTTPException(422, "Esa autorización no incluye ninguna cuenta publicable.")
    ticket = secrets.token_urlsafe(32)
    choices[ticket] = {**grant, "expires": time.time() + 300, "groups": groups}
    return RedirectResponse(f"/?brand={grant['brand']}#accounts/{ticket}")


@app.post("/api/{brand}/selection")
def selection(
    brand: int, request: Request, ticket: str = Body(), index: int | None = Body(None)
):
    expire_grants()
    grant = choices.get(ticket)
    if not grant or grant["brand"] != brand or not own(grant, request):
        raise HTTPException(404, "Selección no disponible. Vuelve a autorizar.")
    if index is None:
        return [
            [
                {
                    "network": o.network,
                    "label": o.label,
                    "remote": o.remote,
                    "handle": o.handle,
                    "followers": o.followers,
                    "agent": grant["provider"] == "youtube_agent",
                }
                for o in group
            ]
            for group in grant["groups"]
        ]
    if not 0 <= index < len(grant["groups"]) or not choices.pop(ticket, None):
        raise HTTPException(409, "Selección inválida.")
    systems.link(brand, grant["provider"], grant["groups"][index], grant["client"])
    return {"linked": True}


# ------------------------------------------------------------- biblioteca


@app.post("/api/{brand}/videos")
def upload(brand: int, file: UploadFile, folder: str = ""):
    video = media.ingest(brand, file.filename or "Video", file.file, folder[:80])
    security.audit("owner", "video.subir", brand, video, file.filename or "")
    after_upload(brand, video)
    return video


@app.get("/api/{brand}/videos/{video}")
def video_file(brand: int, video: str, download: bool = False):
    path = media.path_of(brand, video)
    kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    name = media.get(brand, video)["name"] if download else None
    return FileResponse(path, media_type=kind, filename=name)


@app.get("/api/{brand}/videos/{video}/thumb")
def thumb(brand: int, video: str):
    return FileResponse(
        media.thumbnail(brand, video),
        headers={"Cache-Control": "private, max-age=86400"},
    )


@app.get("/api/{brand}/videos/{video}/srt")
def srt(brand: int, video: str):
    found = analysis.transcript(brand, video)
    if not found:
        raise HTTPException(404, "No hay transcripción con tiempos.")
    return PlainTextResponse(
        media.to_srt(found["segments"]),
        headers={"Content-Disposition": 'attachment; filename="subtitulos.srt"'},
    )


@app.patch("/api/{brand}/videos/{video}")
def organize(
    brand: int,
    video: str,
    name: str | None = Body(None),
    folder: str | None = Body(None),
    tags: list[str] | None = Body(None),
):
    media.organize(brand, video, name, folder, tags)
    return {"ok": True}


@app.delete("/api/{brand}/videos/{video}")
def remove_video(brand: int, video: str):
    media.delete(brand, video)
    security.audit("owner", "video.eliminar", brand, video)
    return {"ok": True}


@app.get("/api/{brand}/videos/{video}/detail")
def video_detail(brand: int, video: str):
    return {
        "analysis": analysis.report(brand, video),
        "proposals": copywriter.proposals(brand, video),
    }


@app.post("/api/{brand}/videos/{video}/analyze")
def analyze(
    brand: int, video: str, force: bool = Body(False), generate: bool = Body(False)
):
    media.get(brand, video)
    return {
        "job": jobs.enqueue(
            brand,
            "analyze",
            video,
            {"video": video, "force": force, "generate": generate},
        )
    }


@app.post("/api/{brand}/videos/{video}/prepare")
def prepare_video(brand: int, video: str):
    """Analiza, adapta el archivo y escribe un borrador por cuenta. No aprueba ni envía."""
    if media.get(brand, video)["kind"] != "video":
        raise HTTPException(422, "Elige un video.")
    return {"job": prepare(brand, video)}


@app.post("/api/{brand}/videos/{video}/generate")
def generate(brand: int, video: str, networks: list[str] | None = Body(None, embed=True)):
    media.get(brand, video)
    if not ai.provider_of(brand):
        raise HTTPException(
            422,
            "Conecta un proveedor en Inteligencia artificial o pide las propuestas a tu asistente por MCP.",
        )
    return {
        "job": jobs.enqueue(
            brand, "generate", video, {"video": video, "networks": networks}
        )
    }


@app.post("/api/{brand}/videos/{video}/render")
def render(brand: int, video: str, recipe: str = Body(embed=True)):
    media.get(brand, video)
    if recipe not in media.RECIPES:
        raise HTTPException(422, "Preparación desconocida.")
    if recipe == "subtitles" and not analysis.transcript(brand, video):
        raise HTTPException(422, "Transcribe el video antes de incrustar subtítulos.")
    return {
        "job": jobs.enqueue(
            brand, "render", f"{video}:{recipe}", {"video": video, "recipe": recipe}
        )
    }


@app.put("/api/{brand}/videos/{video}/transcript")
def transcript(brand: int, video: str, segments: list[dict] = Body(embed=True)):
    analysis.save_transcript(brand, video, segments, "propietario")
    return {"ok": True}


@app.get("/api/{brand}/jobs/{job}")
def job_status(brand: int, job: int):
    return jobs.status(brand, job)


# ---------------------------------------------------------- publicaciones


class Draft(BaseModel):
    video: str
    account: int
    title: str = ""
    description: str = ""
    hashtags: str = ""
    options: dict | None = None
    revision: int = 0
    submit: bool | None = None


@app.post("/api/{brand}/draft")
def draft(brand: int, d: Draft):
    return posts.draft(brand, **d.model_dump())


@app.post("/api/{brand}/check")
def check(brand: int, d: Draft):
    """Valida sin guardar: contadores y avisos con las mismas reglas que la aprobación."""
    with db() as c:
        network = one(
            c, "SELECT network FROM accounts WHERE brand=? AND id=?", brand, d.account
        )["network"]
    hashtags = platforms.clean_hashtags(d.hashtags)
    text = platforms.compose(network, d.title, d.description, hashtags)
    options = posts.clean_options(network, d.options)
    issues = platforms.validate(
        network,
        d.title.strip(),
        d.description.strip(),
        hashtags,
        options,
        media.get(brand, d.video),
        systems.get(brand)["profile"],
    )
    issues += [
        {"level": "warning", "message": m}
        for m in copywriter.warnings(brand, d.video, d.title, d.description)
    ]
    return {
        "text": text,
        "size": platforms.measure(network, text),
        "max": platforms.PLATFORMS[network]["text"]["max"],
        "issues": issues,
    }


@app.post("/api/{brand}/refine")
def refine(
    brand: int,
    video: str = Body(),
    network: str = Body(),
    action: Literal[tuple(ACTIONS)] = Body(),
    title: str = Body(""),
    description: str = Body(""),
    hashtags: str = Body(""),
    request: str = Body(""),
):
    try:
        return copywriter.refine(
            brand, video, network, action, title, description, hashtags, request
        )
    except ai.AIError as e:
        raise HTTPException(502, str(e)) from None


class Item(BaseModel):
    post: int
    revision: int


@app.post("/api/{brand}/approval")
def approval(brand: int, post: int = Body(), revision: int = Body(), approve: bool = Body()):
    return posts.approval(brand, post, revision, approve)


@app.post("/api/{brand}/publish")
def publish(brand: int, item: Item):
    return posts.publish(brand, item.post, item.revision)


@app.post("/api/{brand}/schedule")
def schedule(brand: int, post: int = Body(), revision: int = Body(), when: str = Body()):
    return posts.schedule(brand, post, revision, when)


@app.post("/api/{brand}/unschedule")
def unschedule(brand: int, post: int = Body(embed=True)):
    return posts.unschedule(brand, post)


@app.post("/api/{brand}/resolve")
def resolve(
    brand: int,
    post: int = Body(),
    published: bool = Body(),
    permalink: str = Body(""),
):
    return posts.resolve(brand, post, published, permalink)


@app.get("/api/{brand}/posts/{post}")
def post_detail(brand: int, post: int):
    return posts.detail(brand, post)


@app.delete("/api/{brand}/posts/{post}")
def discard(brand: int, post: int):
    posts.discard(brand, post)
    return {"ok": True}


@app.post("/api/{brand}/posts/{post}/metrics")
def refresh_metrics(brand: int, post: int):
    try:
        return insights.collect(brand, post)
    except (Rejected, Retry, Uncertain, ValueError) as e:
        raise HTTPException(502, str(e)) from None


@app.get("/api/{brand}/insights")
def analytics(brand: int, days: int = 90):
    systems.get(brand)
    return insights.summary(brand, min(max(days, 1), 730))


# --------------------------------------------------------------------- IA


@app.get("/api/{brand}/ai")
def ai_overview(brand: int):
    return ai.overview(brand)


@app.post("/api/{brand}/ai/providers")
def ai_provider(
    brand: int,
    kind: str = Body(),
    name: str = Body("", max_length=80),
    base_url: str = Body("", max_length=300),
    key: str = Body("", max_length=400),
    model: str = Body("", max_length=120),
    provider: int | None = Body(None),
):
    return {"id": ai.save_provider(brand, kind, name, base_url, key, model, provider)}


@app.delete("/api/{brand}/ai/providers/{provider}")
def ai_remove(brand: int, provider: int):
    ai.delete_provider(brand, provider)
    return {"ok": True}


@app.get("/api/{brand}/ai/providers/{provider}/models")
def ai_models(brand: int, provider: int):
    """Sirve también como prueba de conexión: listar modelos no tiene coste."""
    return ai.models(brand, provider)


@app.post("/api/{brand}/ai/settings")
def ai_settings(
    brand: int,
    text: int | None = Body(None),
    transcriber: str | None = Body(None),
    ocr: bool | None = Body(None),
    vision: bool | None = Body(None),
):
    ai.configure(brand, text, transcriber, ocr, vision)
    return ai.overview(brand)["settings"]


# -------------------------------------------------------------------- MCP


@app.get("/api/{brand}/keys")
def key_list(brand: int):
    return keys.listing(brand)


@app.post("/api/{brand}/keys")
def key_create(brand: int, name: str = Body(), scopes: list[str] = Body()):
    return keys.create(brand, name, scopes)


@app.delete("/api/{brand}/keys/{key}")
def key_revoke(brand: int, key: int):
    keys.revoke(brand, key)
    return {"ok": True}


# ---------------------------------------------------------- mantenimiento


@app.get("/api/system/backups")
def backups():
    usage = shutil.disk_usage(settings.root)
    with db() as c:
        size = c.execute("SELECT coalesce(sum(size),0) FROM videos").fetchone()[0]
        sessions = c.execute(
            "SELECT count(*) FROM sessions WHERE expires>?", (time.time(),)
        ).fetchone()[0]
    return {
        "backups": backup.listing(),
        "library": size,
        "free": usage.free,
        "sessions": sessions,
        "root": str(settings.root),
    }


@app.post("/api/system/backups")
def backup_now():
    path = backup.snapshot("manual")
    security.audit("owner", "copia.crear", None, path.name)
    return {"name": path.name}


@app.get("/api/system/backups/{name}")
def backup_file(name: str):
    if name not in {b["name"] for b in backup.listing()}:
        raise HTTPException(404, "No se encontró la copia.")
    return FileResponse(backup.folder() / name, filename=name)


# Enlace firmado y temporal para redes que descargan el archivo desde nuestro servidor.
@app.get("/media/{brand}/{video}/{expires}/{signature}.mp4")
def signed_media(brand: int, video: str, expires: int, signature: str):
    expected = security.sign(f"{brand}/{video}/{expires}")
    if expires < time.time() or not hmac.compare_digest(expected, signature):
        raise HTTPException(404)
    return FileResponse(media.path_of(brand, video), media_type="video/mp4")
