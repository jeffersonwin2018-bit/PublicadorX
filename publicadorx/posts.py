"""Borradores, versiones, aprobación del propietario y paso a la cola de envío."""

import hashlib
import json
import sqlite3
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from . import media, platforms
from .db import db, one, rows
from .security import audit

EDITABLE = ("draft", "review", "approved", "scheduled", "failed")
OPTION_KEYS = {
    "mode": ("inbox", "direct"),
    "privacy": (
        "public",
        "unlisted",
        "private",
        "PUBLIC_TO_EVERYONE",
        "MUTUAL_FOLLOW_FRIENDS",
        "FOLLOWER_OF_CREATOR",
        "SELF_ONLY",
    ),
    "made_for_kids": bool,
    "ai_generated": bool,
    "notify": bool,
    "disable_comment": bool,
    "disable_duet": bool,
    "disable_stitch": bool,
    "own_brand": bool,
    "branded_content": bool,
    "share_to_feed": bool,
    "cover": float,
}
DEFAULTS = {
    "YouTube": {"privacy": "public", "made_for_kids": False},
    "TikTok": {"mode": "inbox"},
    "Instagram": {"share_to_feed": True},
}
ALLOWED = {
    "YouTube": {"privacy", "made_for_kids", "ai_generated", "notify", "cover"},
    "TikTok": {
        "mode",
        "privacy",
        "disable_comment",
        "disable_duet",
        "disable_stitch",
        "own_brand",
        "branded_content",
        "ai_generated",
        "cover",
    },
    "Instagram": {"share_to_feed", "cover"},
}


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def clean_options(network, options):
    result = dict(DEFAULTS.get(network, {}))
    for key, value in (options or {}).items():
        if value is None or key not in ALLOWED.get(network, ()):
            continue
        rule = OPTION_KEYS[key]
        if isinstance(rule, tuple):
            valid = value in rule
        elif rule is bool:
            valid = isinstance(value, bool)
        else:
            valid = isinstance(value, (int, float)) and not isinstance(value, bool)
            valid = valid and 0 <= value < 43200
            value = round(float(value), 2) if valid else value
        if not valid:
            raise HTTPException(422, f"Opción de publicación inválida: {key}.")
        result[key] = value
    return result


def load(c, brand, post):
    p = one(
        c,
        """SELECT p.*,a.network,a.remote,a.label,a.remote LIKE 'demo:%' AS demo,a.status AS account_status FROM posts p
        JOIN accounts a ON a.id=p.account WHERE p.brand=? AND p.id=?""",
        brand,
        post,
    )
    p["options"] = json.loads(p["options"])
    return p


def profile_of(c, brand):
    return json.loads(one(c, "SELECT profile FROM brands WHERE id=?", brand)["profile"])


def check(c, p):
    return platforms.validate(
        p["network"],
        p["title"],
        p["description"],
        p["hashtags"],
        p["options"],
        media.get(p["brand"], p["video"], c),
        profile_of(c, p["brand"]),
    )


def _revoke(c, post):
    c.execute(
        "UPDATE approvals SET revoked_at=? WHERE post=? AND revoked_at IS NULL",
        (time.time(), post),
    )
    c.execute(
        "UPDATE jobs SET state='cancelled',finished_at=? WHERE kind='publish' AND ref=? AND state='queued'",
        (time.time(), str(post)),
    )


def draft(
    brand,
    video,
    account,
    title,
    description,
    revision=0,
    hashtags="",
    options=None,
    actor="owner",
    submit=None,
):
    """Crea (revision=0) o edita una versión. Editar siempre retira la aprobación."""
    title = " ".join((title or "").split())
    description = (description or "").strip()
    hashtags = platforms.clean_hashtags(hashtags)
    if not (title or description):
        raise HTTPException(422, "Escribe un título o una descripción.")
    if len(title) > 300 or len(description) > 10000 or len(hashtags) > 1500:
        raise HTTPException(422, "El texto es demasiado largo.")
    now = time.time()
    with db(write=True) as c:
        media.get(brand, video, c)
        a = one(
            c, "SELECT network FROM accounts WHERE brand=? AND id=?", brand, account
        )
        network = a["network"]
        current = c.execute(
            "SELECT * FROM posts WHERE brand=? AND video=? AND account=?",
            (brand, video, account),
        ).fetchone()
        # Un agente que no envía opciones conserva las que fijó el propietario.
        base = json.loads(current["options"]) if current and options is None else {}
        opts = clean_options(network, options if options is not None else base)
        spec = platforms.PLATFORMS[network]
        size = platforms.measure(
            network, platforms.compose(network, title, description, hashtags)
        )
        if size > spec["text"]["max"]:
            raise HTTPException(
                422,
                f"El texto ocupa {size} de {spec['text']['max']} permitidos en {network}.",
            )
        # Lo que propone un agente queda pendiente de revisión; el propietario decide cuándo enviarlo a revisión.
        ready = submit if submit is not None else actor != "owner"
        status = (
            "review"
            if ready or (current and current["status"] != "draft")
            else "draft"
        )
        if revision == 0:
            if current:
                raise HTTPException(
                    409, "Ya existe una versión para esa cuenta. Indica su revisión."
                )
            row = c.execute(
                """INSERT INTO posts(brand,video,account,title,description,hashtags,options,status,revision,author,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,1,?,?,?) RETURNING id,revision,status""",
                (
                    brand,
                    video,
                    account,
                    title,
                    description,
                    hashtags,
                    canonical(opts),
                    status,
                    actor,
                    now,
                    now,
                ),
            ).fetchone()
        else:
            if (
                not current
                or current["revision"] != revision
                or current["status"] not in EDITABLE
            ):
                raise HTTPException(
                    409, "La versión cambió o ya se envió. Actualiza la página."
                )
            _revoke(c, current["id"])
            row = c.execute(
                """UPDATE posts SET title=?,description=?,hashtags=?,options=?,status=?,revision=revision+1,approval=NULL,
                scheduled_at=NULL,scheduled_by=NULL,requested_by=NULL,result='',author=?,updated_at=?
                WHERE id=? RETURNING id,revision,status""",
                (
                    title,
                    description,
                    hashtags,
                    canonical(opts),
                    status,
                    actor,
                    now,
                    current["id"],
                ),
            ).fetchone()
        c.execute(
            "INSERT INTO post_versions VALUES(?,?,?,?,?,?,?,?)",
            (
                row["id"],
                row["revision"],
                title,
                description,
                hashtags,
                canonical(opts),
                actor,
                now,
            ),
        )
        audit(
            actor,
            "version.crear" if revision == 0 else "version.editar",
            brand,
            row["id"],
            f"revisión {row['revision']}",
            c=c,
        )
        return dict(row)


def approval(brand, post, revision, approve):
    """Solo se llama desde la sesión web del propietario. No existe herramienta MCP para esto."""
    now = time.time()
    with db(write=True) as c:
        p = load(c, brand, post)
        valid = ("draft", "review") if approve else ("approved", "scheduled", "queued")
        if p["revision"] != revision or p["status"] not in valid:
            raise HTTPException(
                409, "La versión cambió. Revisa el contenido actualizado."
            )
        if not approve:
            _revoke(c, post)
            c.execute(
                """UPDATE posts SET status='review',approval=NULL,scheduled_at=NULL,scheduled_by=NULL,requested_by=NULL,
                revision=revision+1,updated_at=? WHERE id=?""",
                (now, post),
            )
            audit("owner", "aprobacion.retirar", brand, post, c=c)
            return {"status": "review", "revision": revision + 1}
        errors = [i["message"] for i in check(c, p) if i["level"] == "error"]
        if p["account_status"] == "unlinked":
            errors.append("Vuelve a vincular la cuenta de destino.")
        if errors:
            raise HTTPException(422, " ".join(errors))
        m = media.get(brand, p["video"], c)
        content = {
            "brand": brand,
            "account": p["account"],
            "network": p["network"],
            "remote": p["remote"],
            "video": p["video"],
            "sha256": m["sha256"],
            "title": p["title"],
            "description": p["description"],
            "hashtags": p["hashtags"],
            "options": canonical(p["options"]),
        }
        content_hash = hashlib.sha256(canonical(content).encode()).hexdigest()
        aid = c.execute(
            f"""INSERT INTO approvals(post,revision,content_hash,approved_by,approved_at,{",".join(content)})
            VALUES(?,?,?,'owner',?,{",".join("?" * len(content))})""",
            (post, revision + 1, content_hash, now, *content.values()),
        ).lastrowid
        c.execute(
            "UPDATE posts SET status='approved',approval=?,revision=revision+1,updated_at=? WHERE id=?",
            (aid, now, post),
        )
        audit(
            "owner",
            "aprobacion.conceder",
            brand,
            post,
            f"{p['network']} · {p['remote']} · {content_hash[:16]}",
            c=c,
        )
        return {"status": "approved", "revision": revision + 1}


def parse_when(c, brand, when):
    """Hora local del sistema («2026-12-31T18:30») o ISO con zona. Devuelve segundos UTC."""
    try:
        moment = datetime.fromisoformat(when)
        if moment.tzinfo is None:
            name = profile_of(c, brand).get("timezone")
            # Sin zona configurada se usa la del equipo que ejecuta el estudio.
            zone = ZoneInfo(name) if name else None
            local = moment.replace(tzinfo=zone) if zone else moment.astimezone()
            # Rechaza horas que no existen por el cambio de horario.
            if (
                datetime.fromtimestamp(local.timestamp(), zone).replace(tzinfo=None)
                != moment
            ):
                raise ValueError
            moment = local
        at = moment.timestamp()
    except (ValueError, OSError, KeyError, TypeError):
        raise HTTPException(422, "Fecha u hora inválida.") from None
    if not time.time() - 60 <= at <= time.time() + 366 * 86400:
        raise HTTPException(422, "Elige una fecha futura dentro de los próximos 12 meses.")
    return at


def _enqueue(c, brand, post, at):
    c.execute(
        "UPDATE jobs SET state='cancelled',finished_at=? WHERE kind='publish' AND ref=? AND state='queued'",
        (time.time(), str(post)),
    )
    try:
        c.execute(
            "INSERT INTO jobs(brand,kind,ref,run_at,created_at) VALUES(?,'publish',?,?,?)",
            (brand, str(post), at, time.time()),
        )
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Ese envío ya está en curso.") from None


def schedule(brand, post, revision, when, actor="owner"):
    with db(write=True) as c:
        p = load(c, brand, post)
        if p["revision"] != revision or p["status"] not in ("approved", "scheduled"):
            raise HTTPException(409, "Falta aprobación de esta versión o ya se envió.")
        if (
            actor != "owner"
            and p["status"] == "scheduled"
            and p["scheduled_by"] == "owner"
        ):
            raise HTTPException(
                403,
                "El propietario fijó esta fecha. Solo él puede cambiarla desde la web.",
            )
        if actor != "owner":
            agent_allowed(c, p)
        at = parse_when(c, brand, when)
        c.execute(
            "UPDATE posts SET status='scheduled',scheduled_at=?,scheduled_by=?,requested_by=?,updated_at=? WHERE id=?",
            (at, actor, actor, time.time(), post),
        )
        _enqueue(c, brand, post, at)
        audit(actor, "envio.programar", brand, post, when, c=c)
        return {"status": "scheduled", "scheduled_at": at, "revision": revision}


def unschedule(brand, post, actor="owner"):
    with db(write=True) as c:
        p = load(c, brand, post)
        if p["status"] != "scheduled":
            raise HTTPException(409, "Esa publicación no está programada.")
        if actor != "owner" and p["scheduled_by"] == "owner":
            raise HTTPException(403, "El propietario fijó esta fecha.")
        c.execute(
            "UPDATE posts SET status='approved',scheduled_at=NULL,scheduled_by=NULL,requested_by=NULL WHERE id=?",
            (post,),
        )
        c.execute(
            "UPDATE jobs SET state='cancelled',finished_at=? WHERE kind='publish' AND ref=? AND state='queued'",
            (time.time(), str(post)),
        )
        audit(actor, "envio.cancelar", brand, post, c=c)
        return {"status": "approved", "revision": p["revision"]}


def agent_allowed(c, p):
    """Google pide un cliente OAuth propio para los flujos de agentes de IA."""
    if p["network"] == "YouTube" and not p["demo"]:
        row = one(c, "SELECT agent_token FROM accounts WHERE id=?", p["account"])
        if not row["agent_token"]:
            raise HTTPException(
                403,
                "YouTube requiere autorizar el cliente OAuth de agentes para este canal. "
                "El propietario puede hacerlo en Cuentas o publicar desde la web.",
            )


def publish(brand, post, revision, actor="owner"):
    """Pone en cola exactamente la revisión aprobada. El envío real ocurre en el trabajador."""
    with db(write=True) as c:
        p = load(c, brand, post)
        retry = p["status"] == "failed" and actor == "owner" and p["approval"]
        if p["revision"] != revision or not (
            p["status"] in ("approved", "scheduled") or retry
        ):
            raise HTTPException(409, "Falta aprobación de esta versión o ya se envió.")
        if actor != "owner":
            if p["status"] == "scheduled" and p["scheduled_by"] == "owner":
                raise HTTPException(
                    403, "El propietario programó esta publicación para otra hora."
                )
            agent_allowed(c, p)
        try:
            c.execute(
                "UPDATE posts SET status='queued',requested_by=?,scheduled_at=NULL,scheduled_by=NULL,result='',updated_at=? WHERE id=?",
                (actor, time.time(), post),
            )
            if p["demo"]:
                message = "Simulación completada. No se envió nada a ninguna red."
                c.execute(
                    "UPDATE posts SET status='simulated',result=?,published_at=? WHERE id=?",
                    (message, time.time(), post),
                )
                audit(actor, "envio.simular", brand, post, c=c)
                return {"status": "simulated", "result": message}
        except sqlite3.IntegrityError:
            raise HTTPException(
                409, "La aprobación ya no es válida. Revisa y aprueba de nuevo."
            ) from None
        _enqueue(c, brand, post, time.time())
        audit(actor, "envio.solicitar", brand, post, c=c)
    return {
        "status": "queued",
        "result": "En cola. Consulta el estado para conocer el resultado real.",
    }


def resolve(brand, post, published, permalink=""):
    """El propietario comprobó a mano un envío «Por verificar»."""
    with db(write=True) as c:
        p = load(c, brand, post)
        if p["status"] != "unknown":
            raise HTTPException(409, "Esa publicación no está pendiente de verificar.")
        if permalink and not permalink.startswith("https://"):
            raise HTTPException(422, "El enlace debe empezar por https://")
        status = "sent" if published else "failed"
        result = (
            "Confirmado por el propietario."
            if published
            else "El propietario comprobó que no se publicó."
        )
        c.execute(
            "UPDATE posts SET status=?,result=?,permalink=coalesce(nullif(?,''),permalink),published_at=?,updated_at=? WHERE id=?",
            (
                status,
                result,
                permalink[:500],
                time.time() if published else None,
                time.time(),
                post,
            ),
        )
        c.execute(
            "UPDATE jobs SET state='cancelled' WHERE kind='reconcile' AND ref=? AND state='queued'",
            (str(post),),
        )
        audit("owner", "envio.resolver", brand, post, status, c=c)
        return {"status": status}


def discard(brand, post):
    with db(write=True) as c:
        p = load(c, brand, post)
        if p["status"] not in ("draft", "review"):
            raise HTTPException(
                409,
                "Solo se descartan borradores. Retira antes la aprobación."
                if p["status"] in ("approved", "scheduled")
                else "Forma parte del historial.",
            )
        if c.execute("SELECT 1 FROM attempts WHERE post=?", (post,)).fetchone():
            raise HTTPException(
                409, "Tiene intentos de envío registrados y se conserva en el historial."
            )
        c.execute("DELETE FROM post_versions WHERE post=?", (post,))
        c.execute("DELETE FROM posts WHERE id=?", (post,))
        audit("owner", "version.descartar", brand, post, c=c)


def listing(brand, status=None):
    with db() as c:
        one(c, "SELECT id FROM brands WHERE id=?", brand)
        items = rows(
            c,
            """SELECT p.id,p.video,p.account,p.title,p.description,p.hashtags,p.options,p.status,p.revision,p.result,
            p.scheduled_at,p.scheduled_by,p.requested_by,p.author,p.permalink,p.provider_id,p.created_at,p.updated_at,p.published_at,
            a.network,a.label,a.remote LIKE 'demo:%' AS demo,v.name AS video_name,v.duration FROM posts p JOIN accounts a ON a.id=p.account
            JOIN videos v ON v.id=p.video WHERE p.brand=? AND (? IS NULL OR p.status=?) ORDER BY coalesce(p.updated_at,0) DESC,p.id DESC""",
            brand,
            status,
            status,
        )
    for p in items:
        p["options"] = json.loads(p["options"])
    return items


def detail(brand, post):
    with db() as c:
        p = load(c, brand, post)
        return {
            "issues": check(c, p),
            "versions": rows(
                c,
                "SELECT revision,title,description,hashtags,author,at FROM post_versions WHERE post=? ORDER BY revision DESC",
                post,
            ),
            "attempts": rows(
                c,
                "SELECT id,actor,phase,started_at,finished_at,outcome,detail FROM attempts WHERE post=? ORDER BY id DESC",
                post,
            ),
            "approval": rows(
                c,
                "SELECT approved_at,revision,network,remote,sha256,content_hash FROM approvals WHERE post=? AND revoked_at IS NULL",
                post,
            ),
        }
