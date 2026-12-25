"""Cola persistente en SQLite y trabajador en segundo plano.

Una sola instancia trabaja a la vez gracias a un arrendamiento en la base. Al arrancar tras un corte:
  · lo que no llegó a la fase «commit» vuelve a la cola (nada era visible todavía);
  · lo que sí llegó queda «Por verificar» y se concilia con el proveedor antes de cualquier reintento.
"""

import json
import logging
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException

from . import media, platforms, systems
from .config import settings
from .connectors.base import Reauthorize, Rejected, Result, Retry, Uncertain
from .db import db, one, rows
from .security import audit, notify, seal, sign, unseal

log = logging.getLogger("publicadorx")
LEASE = 30
BACKOFF = [60, 300, 900]
POLLS = [10, 15, 30, 60, 60, 120, 300, 600, 1800, 3600, 7200, 21600, 43200]
METRIC_TIMES = [3600, 6 * 3600, 86400, 3 * 86400, 7 * 86400, 30 * 86400]
HEAVY = ("prepare", "render", "analyze", "generate")
handlers = {}


def handler(kind):
    def register(fn):
        handlers[kind] = fn
        return fn

    return register


def enqueue(brand, kind, ref="", payload=None, delay=0, c=None):
    """Un trabajo activo por (tipo, referencia): repetir la petición devuelve el mismo."""
    if c is None:
        with db(write=True) as con:
            return enqueue(brand, kind, ref, payload, delay, con)
    row = c.execute(
        "SELECT id FROM jobs WHERE kind=? AND ref=? AND state IN ('queued','running')",
        (kind, str(ref)),
    ).fetchone()
    if row:
        return row["id"]
    now = time.time()
    return c.execute(
        "INSERT INTO jobs(brand,kind,ref,payload,run_at,created_at) VALUES(?,?,?,?,?,?)",
        (brand, kind, str(ref), json.dumps(payload or {}), now + delay, now),
    ).lastrowid


def reschedule(c, job, delay, attempts=None):
    c.execute(
        "UPDATE jobs SET state='queued',run_at=?,attempts=? WHERE id=?",
        (
            time.time() + delay,
            job["attempts"] if attempts is None else attempts,
            job["id"],
        ),
    )


def status(brand, job):
    with db() as c:
        return one(
            c,
            "SELECT id,kind,ref,state,progress,message,created_at,finished_at FROM jobs WHERE brand=? AND id=?",
            brand,
            job,
        )


def active(brand):
    with db() as c:
        return rows(
            c,
            """SELECT id,kind,ref,state,progress,message FROM jobs WHERE brand=? AND (state='running' OR (state='queued' AND run_at<?))
            AND kind NOT IN ('metrics','poll','reconcile')""",
            brand,
            time.time() + 5,
        )


def progress(job, value, message=""):
    with db(write=True) as c:
        c.execute(
            "UPDATE jobs SET progress=?,message=? WHERE id=?",
            (value, message, job["id"]),
        )


# ------------------------------------------------------------------- envío


def set_post(c, post, status, result="", **extra):
    fields = {
        "status": status,
        "result": result[:600],
        "updated_at": time.time(),
        **extra,
    }
    c.execute(
        f"UPDATE posts SET {','.join(k + '=?' for k in fields)} WHERE id=?",
        (*fields.values(), post),
    )


def public_media(brand, video):
    """Enlace firmado y temporal para redes que descargan el archivo (Threads)."""
    if not settings.public_url:
        return None
    expires = int(time.time()) + 3600
    signature = sign(f"{brand}/{video}/{expires}")
    return f"{settings.public_url}/media/{brand}/{video}/{expires}/{signature}.mp4"


def build(p, agent):
    o = json.loads(p["options"]) if isinstance(p["options"], str) else p["options"]
    m = media.get(p["brand"], p["video"])
    connector, ctx = systems.context(
        p["brand"],
        p["account"],
        agent,
        path=settings.root / m["path"],
        title=p["title"],
        description=p["description"],
        hashtags=p["hashtags"],
        options=o,
        duration=m["duration"],
        text=platforms.compose(
            p["network"], p["title"], p["description"], p["hashtags"]
        ),
    )
    ctx.media_url = lambda: public_media(p["brand"], p["video"])
    ctx.cover = lambda: media.frame(p["brand"], p["video"], o.get("cover", 0), 1280)
    return connector, ctx


def finish(p, attempt, result):
    """Traslada la respuesta del proveedor al estado de la publicación."""
    now = time.time()
    label = f"{p['network']} · {p['label']}"
    with db(write=True) as c:
        done = {"finished_at": now, "outcome": result.status, "detail": result.message}
        c.execute(
            "UPDATE attempts SET finished_at=:finished_at,outcome=:outcome,detail=:detail WHERE id=:id",
            {**done, "id": attempt},
        )
        extra = {}
        if result.provider_id:
            extra["provider_id"] = result.provider_id
        if result.permalink:
            extra["permalink"] = result.permalink
        if result.status in ("sent", "inbox"):
            set_post(
                c, p["id"], result.status, result.message, published_at=now, **extra
            )
            notify(
                p["brand"],
                "success",
                f"{label}: "
                + ("publicado" if result.status == "sent" else "en tu bandeja"),
                p["title"] or p["description"][:80],
                "posts",
                c=c,
            )
            if result.status == "sent" and (result.provider_id or p["provider_id"]):
                automation = json.loads(
                    one(c, "SELECT automation FROM brands WHERE id=?", p["brand"])[
                        "automation"
                    ]
                )
                if automation.get("collect_metrics", True):
                    enqueue(
                        p["brand"],
                        "metrics",
                        p["id"],
                        {"step": 0},
                        METRIC_TIMES[0],
                        c,
                    )
            if result.status == "inbox":
                # El propietario termina en la app: se comprueba más tarde si llegó a publicarse.
                enqueue(p["brand"], "poll", f"{p['id']}", {}, 3600, c)
        elif result.status == "processing":
            set_post(c, p["id"], "processing", result.message, **extra)
            enqueue(p["brand"], "poll", p["id"], {}, POLLS[0], c)
        elif result.status == "not_published":
            set_post(c, p["id"], "failed", result.message)
            notify(
                p["brand"],
                "error",
                f"{label}: no se publicó",
                result.message,
                "posts",
                c=c,
            )
        else:
            set_post(
                c,
                p["id"],
                "unknown",
                result.message
                or "Comprueba la red antes de intentar otro envío.",
                **extra,
            )
            notify(
                p["brand"],
                "warning",
                f"{label}: por verificar",
                "No hay confirmación del proveedor. PublicadorX lo comprobará antes de permitir otro envío.",
                "posts",
                c=c,
            )
            enqueue(p["brand"], "reconcile", p["id"], {}, 60, c)
        audit(
            "sistema",
            "envio." + result.status,
            p["brand"],
            p["id"],
            result.message,
            c=c,
        )


def load_post(c, post):
    return one(
        c,
        """SELECT p.*,a.network,a.label,a.remote FROM posts p JOIN accounts a ON a.id=p.account
        AND a.brand=p.brand WHERE p.id=?""",
        post,
    )


@handler("publish")
def do_publish(job):
    post = int(job["ref"])
    with db(write=True) as c:
        p = load_post(c, post)
        if p["status"] not in ("queued", "scheduled"):
            return
        automation = json.loads(
            one(c, "SELECT automation FROM brands WHERE id=?", p["brand"])["automation"]
        )
        limit = 60 * automation.get("max_delay_minutes", 180)
        if (
            p["status"] == "scheduled"
            and time.time() - (p["scheduled_at"] or 0) > limit
        ):
            set_post(
                c,
                post,
                "approved",
                "No se envió: el servidor estaba apagado a la hora programada.",
                scheduled_at=None,
                scheduled_by=None,
            )
            notify(
                p["brand"],
                "warning",
                f"{p['network']} · {p['label']}: horario perdido",
                "Elige otra hora o publícalo ahora.",
                "posts",
                c=c,
            )
            return
        # Tope diario por cuenta, más prudente que el del proveedor.
        sent = c.execute(
            """SELECT count(DISTINCT t.post) FROM attempts t JOIN posts q ON q.id=t.post
            WHERE q.account=? AND t.started_at>? AND t.phase='commit'""",
            (p["account"], time.time() - 86400),
        ).fetchone()[0]
        if sent >= platforms.PLATFORMS[p["network"]]["daily"]:
            set_post(
                c,
                post,
                p["status"],
                "En espera: se alcanzó el límite diario de esta cuenta.",
            )
            reschedule(c, job, 3600)
            return
        # La base vuelve a exigir aquí una aprobación vigente de esta versión exacta.
        try:
            c.execute(
                "UPDATE posts SET status='sending',updated_at=? WHERE id=?",
                (time.time(), post),
            )
        except sqlite3.IntegrityError:
            set_post(c, post, "review", "La aprobación dejó de ser válida.")
            return
        approval = one(c, "SELECT * FROM approvals WHERE id=?", p["approval"])
        actor = p["requested_by"] or "owner"
        attempt = c.execute(
            "INSERT INTO attempts(brand,post,approval,actor,started_at) VALUES(?,?,?,?,?)",
            (p["brand"], post, p["approval"], actor, time.time()),
        ).lastrowid
    phase = {"now": "start"}

    def checkpoint(name, **refs):
        phase["now"] = name
        with db(write=True) as c:
            c.execute(
                "UPDATE attempts SET phase=?,refs=? WHERE id=?",
                (name, seal(refs), attempt),
            )

    try:
        path = media.path_of(p["brand"], p["video"])
        if media.file_hash(path) != approval["sha256"]:
            raise Rejected(
                "El archivo en disco ya no es el que aprobaste. No se envió nada."
            )
        with systems.account_locks[p["account"]]:
            connector, ctx = build(p, actor != "owner")
            ctx.checkpoint = checkpoint
            result = connector.publish(ctx)
    except Rejected as e:
        if isinstance(e, Reauthorize):
            systems.mark(p["account"], "reauthorize", str(e))
        result = Result("not_published", str(e))
    except HTTPException as e:
        result = Result("not_published", e.detail)
    except Exception as e:  # Un fallo inesperado nunca debe tratarse como «no enviado».
        if not isinstance(e, (Retry, Uncertain)):
            log.exception("Fallo al publicar %s", post)
        if phase["now"] == "commit":
            result = Result("unknown", str(e) if isinstance(e, (Retry, Uncertain)) else "Respuesta inesperada del proveedor.")
        elif job["attempts"] < len(BACKOFF):
            delay = max(getattr(e, "after", 0), BACKOFF[job["attempts"]])
            with db(write=True) as c:
                message = f"Reintento en {round(delay / 60)} min. {e if isinstance(e, (Retry, Uncertain)) else 'Error interno.'}"
                c.execute(
                    "UPDATE attempts SET finished_at=?,outcome='retry',detail=? WHERE id=?",
                    (time.time(), message[:500], attempt),
                )
                set_post(c, post, "queued", message)
                reschedule(c, job, delay, job["attempts"] + 1)
            return
        else:
            result = Result("not_published", f"Se agotaron los reintentos. {e}")
    finish(p, attempt, result)


def last_attempt(c, post):
    return one(
        c, "SELECT * FROM attempts WHERE post=? ORDER BY id DESC LIMIT 1", post
    )


def check_provider(post):
    """Pregunta al proveedor qué pasó. No envía contenido nuevo."""
    with db() as c:
        p = load_post(c, post)
        attempt = last_attempt(c, post)
    refs = unseal(attempt["refs"]) if attempt["refs"] else {}
    if p["provider_id"]:
        refs["provider_id"] = p["provider_id"]
    with systems.account_locks[p["account"]]:
        connector, ctx = build(p, attempt["actor"] != "owner")
        return p, attempt, connector.reconcile(ctx, refs)


@handler("poll")
def do_poll(job):
    post = int(job["ref"])
    with db() as c:
        before = load_post(c, post)["status"]
    if before not in ("processing", "inbox"):
        return
    try:
        p, attempt, result = check_provider(post)
    except (Retry, Uncertain, Rejected, HTTPException, KeyError) as e:
        result = Result("processing", str(getattr(e, "detail", e)))
    if before == "inbox":
        if result.status == "sent":
            finish(p, attempt["id"], result)
        elif job["attempts"] < 6:
            with db(write=True) as c:
                reschedule(c, job, 4 * 3600, job["attempts"] + 1)
        return
    if result.status in ("processing", "unknown"):
        number = job["attempts"] + 1
        if number >= len(POLLS):
            with db(write=True) as c:
                set_post(
                    c,
                    post,
                    "unknown",
                    "El proveedor no confirmó el resultado en 24 horas. Compruébalo en la red.",
                )
            return
        with db(write=True) as c:
            reschedule(c, job, POLLS[number], number)
        return
    finish(p, attempt["id"], result)
    if result.status == "inbox":
        with db(write=True) as c:
            reschedule(c, job, 3600, 0)


@handler("reconcile")
def do_reconcile(job):
    post = int(job["ref"])
    with db() as c:
        if load_post(c, post)["status"] != "unknown":
            return
    try:
        p, attempt, result = check_provider(post)
    except (Retry, Uncertain, Rejected, HTTPException, KeyError, TypeError) as e:
        result = Result("unknown", str(getattr(e, "detail", e)))
    if result.status == "unknown":
        number = job["attempts"] + 1
        with db(write=True) as c:
            set_post(c, post, "unknown", result.message)
            if number < 5:
                reschedule(c, job, [0, 180, 600, 1800, 7200][number], number)
        return
    finish(p, attempt["id"], result)


@handler("metrics")
def do_metrics(job):
    from .insights import collect

    post, step = int(job["ref"]), json.loads(job["payload"]).get("step", 0)
    with db() as c:
        p = load_post(c, post)
    try:
        collect(p["brand"], post)
    except (Retry, Uncertain, Rejected, HTTPException, KeyError, ValueError) as e:
        log.info("Métricas de %s: %s", post, getattr(e, "detail", e))
    if step + 1 < len(METRIC_TIMES):
        with db(write=True) as c:
            c.execute(
                "UPDATE jobs SET payload=? WHERE id=?",
                (json.dumps({"step": step + 1}), job["id"]),
            )
            reschedule(
                c, job, METRIC_TIMES[step + 1] - METRIC_TIMES[step], job["attempts"]
            )


@handler("render")
def do_render(job):
    from .analysis import cached, transcript

    data = json.loads(job["payload"])
    srt = None
    if data["recipe"] == "subtitles":
        found = transcript(job["brand"], data["video"])
        srt = media.to_srt(found["segments"]) if found else None
    last = [0]

    def report(value):
        if value - last[0] > 0.03:
            last[0] = value
            progress(job, value, "Preparando video")

    sha = media.get(job["brand"], data["video"])["sha256"]
    loudness = (cached(job["brand"], sha, "tecnica") or {}).get("loudness")
    new = media.render(job["brand"], data["video"], data["recipe"], srt, report, loudness)
    with db(write=True) as c:
        notify(
            job["brand"],
            "success",
            "Nueva versión del video lista para revisar",
            media.RECIPES[data["recipe"]],
            f"studio/{new}",
            c=c,
        )
        c.execute("UPDATE jobs SET payload=? WHERE id=?", (json.dumps({**data, "result": new}), job["id"]))
    return new


@handler("analyze")
def do_analyze(job):
    from . import analysis, copywriter

    data = json.loads(job["payload"])
    analysis.analyze(
        job["brand"],
        data["video"],
        data.get("force", False),
        lambda v, m: progress(job, v, m),
    )
    if data.get("generate"):
        progress(job, 0.92, "Redactando propuestas")
        copywriter.generate(job["brand"], data["video"])


@handler("prepare")
def do_prepare(job):
    """Del archivo recién subido a un borrador por cuenta. Nunca aprueba ni envía."""
    from . import ai, analysis, copywriter

    brand, data = job["brand"], json.loads(job["payload"])
    video = data["video"]
    report = analysis.analyze(brand, video, False, lambda v, m: progress(job, v * 0.5, m))
    if data.get("optimize"):
        loudness = (report.get("tecnica") or {}).get("loudness")
        if any(media.network_changes(media.get(brand, video), loudness)):
            with db() as c:
                made = c.execute(
                    "SELECT id FROM videos WHERE brand=? AND parent=? AND recipe='networks'",
                    (brand, video),
                ).fetchone()
            last = [0]

            def advance(value):
                if value - last[0] > 0.03:
                    last[0] = value
                    progress(job, 0.5 + value * 0.35, "Adaptando el archivo a todas las redes")

            # Repetir el trabajo tras un fallo no crea otra copia.
            video = made["id"] if made else media.render(
                brand, video, "networks", progress=advance, loudness=loudness
            )
    if data.get("generate") and ai.provider_of(brand):
        progress(job, 0.88, "Escribiendo el texto de cada red")
        copywriter.generate(brand, video)


@handler("generate")
def do_generate(job):
    from . import copywriter

    data = json.loads(job["payload"])
    progress(job, 0.2, "Redactando propuestas")
    copywriter.generate(job["brand"], data["video"], data.get("networks"))


@handler("daily")
def do_daily(job):
    """Copia de seguridad, revisión de permisos y limpieza."""
    from .backup import snapshot

    now = time.time()
    snapshot("diaria")
    for path in settings.root.glob("chunks-*/*"):
        if path.stat().st_mtime < now - 86400:
            path.unlink(missing_ok=True)
    with db(write=True) as c:
        c.execute(
            "DELETE FROM jobs WHERE state IN ('done','cancelled') AND created_at<?",
            (now - 30 * 86400,),
        )
        c.execute("DELETE FROM oauth_codes WHERE expires<?", (now,))
        c.execute(
            "DELETE FROM notifications WHERE seen=1 AND at<?", (now - 60 * 86400,)
        )
        linked = rows(
            c,
            "SELECT id,brand,network,label,expires_at FROM accounts WHERE token IS NOT NULL AND status<>'reauthorize'",
        )
        reschedule(c, job, 86400, 0)
    for a in linked:
        try:
            systems.verify(a["brand"], a["id"])  # También renueva los tokens que rotan.
        except HTTPException:
            continue
        if a["expires_at"] and a["expires_at"] < now + 7 * 86400:
            notify(
                a["brand"],
                "warning",
                f"El permiso de {a['network']} · {a['label']} caduca pronto",
                "Vuelve a autorizar la cuenta para no interrumpir las publicaciones.",
                "accounts",
            )


# -------------------------------------------------------------- trabajador


class Worker:
    def __init__(self, size=4):
        self.id, self.size = uuid.uuid4().hex, size
        self.stopping = threading.Event()
        self.wake = threading.Event()
        self.running = set()
        self.lock = threading.Lock()
        self.leader = False
        self.seen = 0
        # La cola pesada (video e IA) no bloquea los envíos programados.
        self.light = ThreadPoolExecutor(size, "px-envio")
        self.heavy = ThreadPoolExecutor(1, "px-video")

    def lease(self):
        now = time.time()
        with db(write=True) as c:
            row = c.execute("SELECT * FROM lease WHERE id=1").fetchone()
            if row and row["holder"] != self.id and row["expires"] > now:
                self.leader = False
                return False
            c.execute(
                "INSERT INTO lease VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET holder=excluded.holder,expires=excluded.expires",
                (self.id, now + LEASE),
            )
            if not self.leader:
                self.recover(c)
                enqueue(None, "daily", "daily", c=c)
                self.leader = True
        return True

    @staticmethod
    def recover(c):
        """Nadie más tiene el arrendamiento: lo que figure «en marcha» quedó a medias."""
        for job in rows(c, "SELECT * FROM jobs WHERE state='running'"):
            if job["kind"] != "publish":
                if job["attempts"] >= 2 and job["kind"] in HEAVY:
                    c.execute(
                        "UPDATE jobs SET state='failed',message='Se interrumpió varias veces.',finished_at=? WHERE id=?",
                        (time.time(), job["id"]),
                    )
                else:
                    reschedule(c, job, 0, job["attempts"] + 1)
                continue
            p = load_post(c, int(job["ref"]))
            if p["status"] == "sending":
                attempt = last_attempt(c, p["id"])
                if attempt["phase"] == "commit":
                    c.execute(
                        "UPDATE attempts SET finished_at=?,outcome='unknown',detail='El servidor se reinició durante el envío.' WHERE id=?",
                        (time.time(), attempt["id"]),
                    )
                    set_post(
                        c,
                        p["id"],
                        "unknown",
                        "El servidor se reinició durante el envío. Comprobando con el proveedor.",
                    )
                    c.execute(
                        "UPDATE jobs SET state='done',finished_at=? WHERE id=?",
                        (time.time(), job["id"]),
                    )
                    enqueue(p["brand"], "reconcile", p["id"], c=c)
                    continue
                c.execute(
                    "UPDATE attempts SET finished_at=?,outcome='retry',detail='Interrumpido antes de publicar.' WHERE id=?",
                    (time.time(), attempt["id"]),
                )
                set_post(c, p["id"], "queued", "Se reanudó tras reiniciar el servidor.")
            reschedule(c, job, 0)
        # Estados sin trabajo asociado, por ejemplo tras restaurar una copia.
        for p in rows(
            c,
            """SELECT id,brand,status FROM posts WHERE status IN ('processing','unknown','sending') AND NOT EXISTS
            (SELECT 1 FROM jobs WHERE ref=CAST(posts.id AS TEXT) AND kind IN ('publish','poll','reconcile') AND state='queued')""",
        ):
            if p["status"] == "processing":
                enqueue(p["brand"], "poll", p["id"], c=c)
            elif p["status"] == "sending":
                set_post(c, p["id"], "unknown", "Envío interrumpido.")
                enqueue(p["brand"], "reconcile", p["id"], c=c)

    def claim(self, heavy):
        kinds = HEAVY
        test = "IN" if heavy else "NOT IN"
        with db(write=True) as c:
            row = c.execute(
                f"""UPDATE jobs SET state='running' WHERE id=(SELECT id FROM jobs WHERE state='queued' AND run_at<=?
                AND kind {test} ({",".join("?" * len(kinds))}) ORDER BY run_at LIMIT 1) RETURNING *""",
                (time.time(), *kinds),
            ).fetchone()
            return dict(row) if row else None

    def execute(self, job):
        try:
            handlers[job["kind"]](job)
            state, message = "done", ""
        except HTTPException as e:
            state, message = "failed", str(e.detail)
        except (Rejected, Retry, Uncertain, ValueError) as e:
            state, message = "failed", str(e)[:400]
        except Exception:
            log.exception("Trabajo %s (%s)", job["id"], job["kind"])
            state, message = "failed", "Error interno. Consulta el registro del servidor."
        with db(write=True) as c:
            c.execute(
                "UPDATE jobs SET state=?,message=?,progress=1,finished_at=? WHERE id=? AND state='running'",
                (state, message, time.time(), job["id"]),
            )
            if state == "failed" and job["kind"] in HEAVY:
                names = {
                    "prepare": "la preparación automática",
                    "analyze": "el análisis",
                    "generate": "la redacción",
                    "render": "la preparación",
                }
                notify(
                    job["brand"],
                    "error",
                    f"Falló {names[job['kind']]}",
                    message,
                    "studio",
                    c=c,
                )
            if state == "failed" and job["kind"] == "daily":
                enqueue(None, "daily", "daily", delay=3600, c=c)

    def _run(self, job, heavy):
        try:
            self.execute(job)
        finally:
            with self.lock:
                self.running.discard((job["id"], heavy))
            self.wake.set()

    def tick(self):
        """Reparte lo pendiente. Devuelve cuántos trabajos empezó."""
        started = 0
        for heavy, pool, size in (
            (False, self.light, self.size),
            (True, self.heavy, 1),
        ):
            while True:
                with self.lock:
                    if sum(1 for _, h in self.running if h == heavy) >= size:
                        break
                job = self.claim(heavy)
                if not job:
                    break
                with self.lock:
                    self.running.add((job["id"], heavy))
                pool.submit(self._run, job, heavy)
                started += 1
        return started

    def loop(self):
        renewed = 0
        while not self.stopping.is_set():
            try:
                if time.time() - renewed > LEASE / 3:
                    renewed = time.time() if self.lease() else 0
                self.seen = time.time()
                if self.leader:
                    self.tick()
            except Exception:
                log.exception("Fallo del planificador")
            self.wake.wait(1)
            self.wake.clear()

    def start(self):
        self.thread = threading.Thread(
            target=self.loop, name="px-planificador", daemon=True
        )
        self.thread.start()

    def stop(self):
        self.stopping.set()
        self.wake.set()
        self.thread.join(10)
        self.light.shutdown(wait=True, cancel_futures=True)
        self.heavy.shutdown(wait=False, cancel_futures=True)
        if self.leader and not self.running:
            with db(write=True) as c:
                c.execute("DELETE FROM lease WHERE holder=?", (self.id,))

    def healthy(self):
        return time.time() - self.seen < 60


def drain(limit=50):
    """Ejecuta en este hilo lo vencido. Para pruebas y herramientas de línea de comandos."""
    worker = Worker(1)
    for _ in range(limit):
        job = worker.claim(False) or worker.claim(True)
        if not job:
            return
        worker.execute(job)
