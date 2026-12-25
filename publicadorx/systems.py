"""Sistemas (marcas), aplicaciones OAuth y cuentas sociales vinculadas."""

import json
import re
import sqlite3
import threading
import time
from collections import defaultdict

import httpx
from fastapi import HTTPException

from .config import BASE, settings
from .connectors import CONNECTORS, for_network
from .connectors.base import Context, Reauthorize, Rejected, Retry, Uncertain
from .db import NETWORKS, db, one, rows
from .media import text
from .security import audit, notify, seal, unseal

PROFILE_TEXT = {
    "description": 1500,
    "goals": 1000,
    "audience": 1000,
    "country": 80,
    "language": 40,
    "timezone": 60,
    "personality": 600,
    "tone": 600,
    "instructions": 4000,
    "preferences": 1500,
    "color": 9,
    "accent": 9,
    "intent": 20,
}
PROFILE_LISTS = {
    "products": 60,
    "links": 30,
    "ctas": 30,
    "hashtags": 40,
    "banned": 80,
}
AUTOMATION = {
    "analyze_on_upload": False,
    "generate_after_analysis": False,
    "make_compatible": True,
    "collect_metrics": True,
    "max_delay_minutes": 180,
}
# Un refresh token que rota (TikTok, X) no se puede usar desde dos hilos a la vez.
account_locks = defaultdict(threading.RLock)


def create(name, purpose=""):
    with db(write=True) as c:
        try:
            brand = c.execute(
                "INSERT INTO brands(name,purpose) VALUES(?,?)",
                (text(name, 60, "Nombre"), text(purpose, 160, "Objetivo", empty=True)),
            ).lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Ya existe un sistema con ese nombre.") from None
        audit("owner", "sistema.crear", brand, name, c=c)
        return brand


def clean_profile(data):
    profile = {}
    for key, limit in PROFILE_TEXT.items():
        if data.get(key):
            profile[key] = text(str(data[key]), limit, key)
    for key, limit in PROFILE_LISTS.items():
        items = data.get(key) or []
        if not isinstance(items, list):
            raise HTTPException(422, f"{key} debe ser una lista.")
        cleaned = [str(i).strip()[:600] for i in items if str(i).strip()][:limit]
        if cleaned:
            profile[key] = cleaned
    for key in ("color", "accent"):
        if key in profile and not re.fullmatch(r"#[0-9a-fA-F]{6}", profile[key]):
            raise HTTPException(422, "El color debe tener el formato #RRGGBB.")
    if "timezone" in profile:
        from zoneinfo import ZoneInfo

        try:
            ZoneInfo(profile["timezone"])
        except (ValueError, KeyError, OSError):
            raise HTTPException(422, "Zona horaria desconocida.") from None
    templates = data.get("templates") or {}
    if templates:
        profile["templates"] = {
            n: str(v).strip()[:1500]
            for n, v in templates.items()
            if n in NETWORKS and str(v).strip()
        }
    return profile


def update(
    brand, name=None, purpose=None, profile=None, automation=None, networks=None
):
    with db(write=True) as c:
        current = one(c, "SELECT * FROM brands WHERE id=?", brand)
        merged = {**AUTOMATION, **json.loads(current["automation"])}
        for key, value in (automation or {}).items():
            if key in AUTOMATION:
                if type(value) is not type(AUTOMATION[key]):
                    raise HTTPException(422, f"Valor inválido para {key}.")
                merged[key] = value
        merged["max_delay_minutes"] = min(max(merged["max_delay_minutes"], 5), 1440)
        try:
            c.execute(
                "UPDATE brands SET name=?,purpose=?,profile=?,automation=? WHERE id=?",
                (
                    text(name, 60, "Nombre") if name is not None else current["name"],
                    text(purpose, 160, "Objetivo", empty=True)
                    if purpose is not None
                    else current["purpose"],
                    json.dumps(clean_profile(profile), ensure_ascii=False)
                    if profile is not None
                    else current["profile"],
                    json.dumps(merged),
                    brand,
                ),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Ya existe un sistema con ese nombre.") from None
        audit("owner", "sistema.editar", brand, c=c)


def archive(brand, archived):
    """Oculta un sistema sin borrar su historial. Retira las claves MCP y detiene su agenda."""
    with db(write=True) as c:
        one(c, "SELECT id FROM brands WHERE id=?", brand)
        if archived:
            if c.execute(
                "SELECT 1 FROM posts WHERE brand=? AND status IN ('scheduled','queued','sending','processing')",
                (brand,),
            ).fetchone():
                raise HTTPException(
                    409, "Tiene envíos programados o en curso. Cancélalos antes."
                )
            c.execute(
                "UPDATE mcp_keys SET revoked_at=? WHERE brand=? AND revoked_at IS NULL",
                (time.time(), brand),
            )
        c.execute("UPDATE brands SET archived=? WHERE id=?", (int(archived), brand))
        audit("owner", "sistema.archivar" if archived else "sistema.restaurar", brand, c=c)


def set_logo(brand, stream):
    from . import media

    raw = stream.read(2 * 1024**2 + 1)
    ext = ".png" if raw.startswith(b"\x89PNG") else ".jpg"
    if len(raw) > 2 * 1024**2 or not raw.startswith((b"\x89PNG", b"\xff\xd8")):
        raise HTTPException(422, "Usa un PNG o JPG de hasta 2 MiB.")
    with db() as c:
        one(c, "SELECT id FROM brands WHERE id=?", brand)
    directory = settings.root / "logos"
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / f"{brand}{ext}"
    temporary = directory / f"{brand}-nuevo{ext}"
    temporary.write_bytes(raw)
    try:
        media.image_probe(temporary)
    except Exception:
        temporary.unlink()
        raise HTTPException(422, "La imagen no es válida.") from None
    temporary.replace(path)
    with db(write=True) as c:
        c.execute("UPDATE brands SET logo=? WHERE id=?", (f"logos/{path.name}", brand))


def picture(table, brand, row=None):
    """Ruta de un logotipo o foto de cuenta, siempre dentro del sistema indicado."""
    with db() as c:
        found = (
            one(c, "SELECT logo AS path FROM brands WHERE id=?", brand)
            if table == "brands"
            else one(c, "SELECT avatar AS path FROM accounts WHERE brand=? AND id=?", brand, row)
        )
    path = settings.root / (found["path"] or "-")
    if not path.is_file():
        raise HTTPException(404, "Sin imagen.")
    return path


def meta_public():
    """Identificadores públicos de la app de Meta para rellenar el formulario."""
    for path in (settings.root / "meta-public.json", BASE / "meta-public.json"):
        if path.is_file():
            data = json.loads(path.read_text())
            return {
                k: data[k]
                for k in ("key", "config_id")
                if str(data.get(k, "")).isdigit()
            }
    return {}


def get(brand):
    with db() as c:
        b = one(
            c,
            "SELECT id,name,purpose,profile,automation,ai,logo FROM brands WHERE id=?",
            brand,
        )
    b["profile"] = json.loads(b["profile"])
    b["automation"] = {**AUTOMATION, **json.loads(b["automation"])}
    b["ai"] = json.loads(b["ai"])
    b["logo"] = bool(b["logo"])
    return b


def listing():
    with db() as c:
        items = rows(
            c,
            """SELECT b.id,b.name,b.purpose,b.priority,b.profile,b.logo IS NOT NULL AS logo,
            (SELECT count(*) FROM accounts a WHERE a.brand=b.id AND a.token IS NOT NULL) AS linked,
            (SELECT count(*) FROM posts p WHERE p.brand=b.id AND p.status='review') AS review,
            (SELECT count(*) FROM posts p WHERE p.brand=b.id AND p.status='scheduled') AS scheduled,
            b.archived FROM brands b ORDER BY b.priority DESC,b.id""",
        )
        clients = {
            (r["brand"], r["provider"])
            for r in rows(c, "SELECT brand,provider FROM social_clients")
        }
    for b in items:
        profile = json.loads(b.pop("profile"))
        b["color"] = profile.get("color", "#6d5dfc")
        b["timezone"] = profile.get("timezone", "")
        b["clients"] = {p: (b["id"], p) in clients for p in CONNECTORS}
    return items


# ------------------------------------------------------------- aplicaciones


def client_of(brand, provider):
    with db() as c:
        row = c.execute(
            "SELECT config FROM social_clients WHERE brand=? AND provider=?",
            (brand, provider),
        ).fetchone()
    return unseal(row["config"]) if row else None


def set_client(brand, provider, client):
    if provider not in CONNECTORS:
        raise HTTPException(404, "Proveedor desconocido.")
    networks = CONNECTORS[provider].networks
    same = {"client_id", "key"}
    with db(write=True) as c:
        one(c, "SELECT id FROM brands WHERE id=?", brand)
        column = "agent_token" if provider == "youtube_agent" else "token"
        linked = c.execute(
            f"SELECT 1 FROM accounts WHERE brand=? AND network IN ({','.join('?' * len(networks))}) AND {column} IS NOT NULL",
            (brand, *networks),
        ).fetchone()
        previous = client_of(brand, provider)
        # Con cuentas vinculadas se puede rotar el secreto, no cambiar de aplicación.
        if linked and (
            not previous
            or {k: previous.get(k) for k in same} != {k: client.get(k) for k in same}
        ):
            raise HTTPException(
                409,
                "Ya hay una cuenta vinculada con otra aplicación. Desvincúlala antes de cambiarla.",
            )
        other = "youtube" if provider == "youtube_agent" else "youtube_agent"
        if provider in ("youtube", "youtube_agent"):
            sibling = client_of(brand, other)
            if sibling and sibling["client_id"] == client["client_id"]:
                raise HTTPException(
                    422,
                    "El cliente de agentes debe ser distinto del cliente estándar. Crea otro en Google Cloud marcando «Use this client for an AI-powered agent».",
                )
        c.execute(
            """INSERT INTO social_clients(brand,provider,config) VALUES(?,?,?)
            ON CONFLICT(brand,provider) DO UPDATE SET config=excluded.config""",
            (brand, provider, seal(client)),
        )
        audit("owner", "aplicacion.configurar", brand, provider, c=c)


def set_social_client(
    brand, provider, key, secret, config_id="", direct=False, metrics=False
):
    if provider not in CONNECTORS or provider.startswith("youtube"):
        raise HTTPException(404, "Proveedor desconocido.")
    client = {
        "key": text(key, 150, "Identificador"),
        "secret": text(secret, 300, "Secreto"),
    }
    if provider == "meta" and not client["key"].isdigit():
        raise HTTPException(422, "El ID de aplicación de Meta debe ser numérico.")
    if config_id.strip():
        if provider != "meta" or not re.fullmatch(r"[0-9]{1,100}", config_id.strip()):
            raise HTTPException(
                422, "El ID de configuración de Meta debe ser numérico."
            )
        client["config_id"] = config_id.strip()
    if direct:
        client["direct"] = True
    if metrics:
        client["metrics"] = True
    set_client(brand, provider, client)


def reuse_client(brand, provider, source):
    """Copia solo el registro de la aplicación. Nunca cuentas, tokens ni aprobaciones."""
    client = client_of(source, provider)
    if not client:
        raise HTTPException(404, "Configura primero la aplicación de origen.")
    set_client(brand, provider, client)


# ----------------------------------------------------------------- cuentas


def add_demo(brand, network, label):
    if network not in NETWORKS:
        raise HTTPException(422, "Red desconocida.")
    label = text(label, 150, "Nombre")
    with db(write=True) as c:
        one(c, "SELECT id FROM brands WHERE id=?", brand)
        c.execute(
            """INSERT INTO accounts(brand,network,label,remote,created_at) VALUES(?,?,?,?,?)
            ON CONFLICT(brand,network,remote) DO UPDATE SET label=excluded.label""",
            (brand, network, label, "demo:" + label.lower(), time.time()),
        )


def link(brand, provider, options, client):
    """Guarda cuentas cuya identidad acaba de confirmar la API del proveedor."""
    now = time.time()
    with db(write=True) as c:
        one(c, "SELECT id FROM brands WHERE id=?", brand)
        if not client or client_of(brand, provider) != client:
            raise HTTPException(409, "Cambió la aplicación. Vuelve a autorizar.")
        for o in options:
            if not (o.remote and o.token and o.network in NETWORKS):
                raise HTTPException(422, "Cuenta inválida.")
            if provider == "youtube_agent":
                if not c.execute(
                    "UPDATE accounts SET agent_token=? WHERE brand=? AND network='YouTube' AND remote=? AND token IS NOT NULL",
                    (seal(o.token), brand, o.remote),
                ).rowcount:
                    raise HTTPException(
                        409,
                        "El canal autorizado para agentes no coincide con el canal vinculado en este sistema.",
                    )
                audit("owner", "cuenta.autorizar_agente", brand, o.remote, c=c)
                continue
            if c.execute(
                "SELECT 1 FROM accounts WHERE network=? AND remote=? AND brand<>? AND token IS NOT NULL",
                (o.network, o.remote, brand),
            ).fetchone():
                raise HTTPException(
                    409,
                    f"Esa cuenta de {o.network} ya pertenece a otro sistema. Autoriza otra cuenta.",
                )
            c.execute(
                """INSERT INTO accounts(brand,network,label,remote,token,handle,scopes,status,checked_at,expires_at,followers,created_at)
                VALUES(?,?,?,?,?,?,?,'verified',?,?,?,?)
                ON CONFLICT(brand,network,remote) DO UPDATE SET label=excluded.label,token=excluded.token,handle=excluded.handle,
                scopes=excluded.scopes,status='verified',status_detail='',checked_at=excluded.checked_at,
                expires_at=excluded.expires_at,followers=excluded.followers""",
                (
                    brand,
                    o.network,
                    text(o.label, 150, "Cuenta"),
                    o.remote,
                    seal(o.token),
                    o.handle,
                    json.dumps(o.scopes),
                    now,
                    o.expires_at,
                    o.followers,
                    now,
                ),
            )
            audit(
                "owner",
                "cuenta.vincular",
                brand,
                f"{o.network} · {o.remote}",
                o.label,
                c=c,
            )
    for o in options:
        if provider != "youtube_agent":
            save_avatar(brand, o)


def save_avatar(brand, option):
    """Copia local de la foto: las URL de los proveedores caducan y delatarían visitas."""
    if not option.avatar_url.startswith("https://"):
        return
    try:
        with httpx.stream(
            "GET", option.avatar_url, timeout=10, follow_redirects=True
        ) as r:
            r.raise_for_status()
            data = b""
            for chunk in r.iter_bytes():
                data += chunk
                if len(data) > 2 * 1024**2:
                    return
    except httpx.HTTPError:
        return
    ext = (
        ".png"
        if data.startswith(b"\x89PNG")
        else ".jpg"
        if data.startswith(b"\xff\xd8")
        else ".webp"
        if data[8:12] == b"WEBP"
        else ""
    )
    if not ext:
        return
    with db(write=True) as c:
        row = c.execute(
            "SELECT id FROM accounts WHERE brand=? AND network=? AND remote=?",
            (brand, option.network, option.remote),
        ).fetchone()
        if not row:
            return
        directory = settings.root / "avatars"
        directory.mkdir(mode=0o700, exist_ok=True)
        (directory / f"{row['id']}{ext}").write_bytes(data)
        c.execute(
            "UPDATE accounts SET avatar=? WHERE id=?",
            (f"avatars/{row['id']}{ext}", row["id"]),
        )


def accounts(brand):
    with db() as c:
        one(c, "SELECT id FROM brands WHERE id=?", brand)
        items = rows(
            c,
            """SELECT id,network,label,remote,handle,scopes,status,status_detail,checked_at,expires_at,followers,
            avatar IS NOT NULL AS avatar,remote LIKE 'demo:%' AS demo,agent_token IS NOT NULL AS agent FROM accounts
            WHERE brand=? AND status<>'unlinked' ORDER BY token IS NULL,id""",
            brand,
        )
    for a in items:
        a["scopes"] = json.loads(a["scopes"])
        a["status"] = "demo" if a["demo"] else a["status"]
    return items


def context(brand, account, agent=False, **content):
    """Reúne lo necesario para hablar con un proveedor en nombre de una cuenta del sistema."""
    with db() as c:
        a = one(
            c,
            "SELECT * FROM accounts WHERE brand=? AND id=? AND token IS NOT NULL",
            brand,
            account,
        )
    agent = agent and a["network"] == "YouTube"
    connector = for_network(a["network"], agent)
    column = "agent_token" if agent else "token"
    if not a[column]:
        raise Reauthorize("Falta autorizar el cliente de agentes para este canal.")
    token = unseal(a[column])
    if isinstance(token, str):  # Formato de la primera versión.
        token = (
            {"access": token} if connector.provider == "meta" else {"refresh": token}
        )
    a["scopes"] = json.loads(a["scopes"])
    a.pop("token"), a.pop("agent_token")

    def save(new):
        with db(write=True) as c:
            c.execute(
                f"UPDATE accounts SET {column}=? WHERE id=? AND {column} IS NOT NULL",
                (seal(new), account),
            )

    return connector, Context(
        account=a,
        client=client_of(brand, connector.provider),
        token=token,
        save_token=save,
        agent=agent,
        **content,
    )


def mark(account, status, detail=""):
    with db(write=True) as c:
        a = one(
            c, "SELECT brand,network,label,status FROM accounts WHERE id=?", account
        )
        c.execute(
            "UPDATE accounts SET status=?,status_detail=?,checked_at=? WHERE id=?",
            (status, detail[:300], time.time(), account),
        )
        if status == "reauthorize" and a["status"] != "reauthorize":
            notify(
                a["brand"],
                "error",
                f"Vuelve a autorizar {a['network']} · {a['label']}",
                detail,
                "accounts",
                c=c,
            )


def verify(brand, account):
    """Confirma con la API que el permiso sigue perteneciendo a la cuenta vinculada."""
    with db() as c:
        one(
            c,
            "SELECT id FROM accounts WHERE brand=? AND id=? AND token IS NOT NULL",
            brand,
            account,
        )
    with account_locks[account]:
        try:
            connector, ctx = context(brand, account)
            o = connector.profile(ctx)
        except Reauthorize as e:
            mark(account, "reauthorize", str(e))
            raise HTTPException(502, str(e)) from None
        except (Rejected, Retry, Uncertain) as e:
            mark(account, "error", str(e))
            raise HTTPException(502, f"No se pudo confirmar la identidad. {e}") from None
        except (KeyError, TypeError, ValueError, IndexError):
            mark(account, "error", "Respuesta inesperada del proveedor.")
            raise HTTPException(
                502, "No se pudo confirmar la identidad: respuesta inesperada."
            ) from None
    with db(write=True) as c:
        c.execute(
            """UPDATE accounts SET label=?,handle=?,followers=?,expires_at=coalesce(?,expires_at),
            scopes=CASE WHEN ?='[]' THEN scopes ELSE ? END WHERE id=?""",
            (
                o.label[:150],
                o.handle,
                o.followers,
                o.expires_at,
                json.dumps(o.scopes),
                json.dumps(o.scopes),
                account,
            ),
        )
    mark(account, "verified")
    save_avatar(brand, o)
    return {
        "verified": True,
        "network": o.network,
        "remote": o.remote,
        "label": o.label,
    }


def unlink(brand, account):
    """Borra el permiso local e intenta retirarlo en el proveedor. El historial se conserva."""
    with db() as c:
        a = one(c, "SELECT * FROM accounts WHERE brand=? AND id=?", brand, account)
        if c.execute(
            "SELECT 1 FROM posts WHERE account=? AND status IN ('queued','sending','processing')",
            (account,),
        ).fetchone():
            raise HTTPException(409, "Hay un envío en curso. Espera a que termine.")
    revoked = False
    if a["token"]:
        try:
            connector, ctx = context(brand, account)
            connector.revoke(ctx)
            revoked = connector.provider in ("youtube", "tiktok")
        except (Rejected, Retry, Uncertain, KeyError, TypeError):
            pass
    now = time.time()
    with db(write=True) as c:
        c.execute(
            """UPDATE approvals SET revoked_at=? WHERE revoked_at IS NULL AND post IN
            (SELECT id FROM posts WHERE account=? AND status IN ('approved','scheduled','failed'))""",
            (now, account),
        )
        c.execute(
            """UPDATE jobs SET state='cancelled' WHERE kind='publish' AND state='queued'
            AND ref IN (SELECT CAST(id AS TEXT) FROM posts WHERE account=?)""",
            (account,),
        )
        c.execute(
            "UPDATE posts SET status='review',approval=NULL,scheduled_at=NULL WHERE account=? AND status IN ('approved','scheduled')",
            (account,),
        )
        if c.execute("SELECT 1 FROM posts WHERE account=?", (account,)).fetchone():
            c.execute(
                "UPDATE accounts SET token=NULL,agent_token=NULL,status='unlinked' WHERE id=?",
                (account,),
            )
        else:
            c.execute("DELETE FROM accounts WHERE id=?", (account,))
        audit(
            "owner",
            "cuenta.desvincular",
            brand,
            f"{a['network']} · {a['remote']}",
            c=c,
        )
    return {"unlinked": True, "revoked_at_provider": revoked}
