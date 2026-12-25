"""SQLite, migraciones versionadas y restricciones de aprobación en la propia base."""

import json
import os
import sqlite3
import time
from contextlib import contextmanager

from cryptography.fernet import Fernet
from fastapi import HTTPException

from .config import settings

INITIAL_BRANDS = (("Jinfax", "Contenido personal"), ("Xapiensys", "Ventas"))
MAIN_NETWORKS = ["Facebook", "Instagram", "TikTok", "YouTube"]
NETWORKS = ["Instagram", "Facebook", "YouTube", "TikTok", "X", "LinkedIn", "Threads"]


@contextmanager
def db(write=False):
    con = sqlite3.connect(settings.root / "studio.sqlite", timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        with con:
            if write:
                con.execute("BEGIN IMMEDIATE")
            yield con
    finally:
        con.close()


def one(c, sql, *args):
    row = c.execute(sql, args).fetchone()
    if not row:
        raise HTTPException(404, "No se encontró en este sistema.")
    return dict(row)


def rows(c, sql, *args):
    return [dict(r) for r in c.execute(sql, args)]


def columns(c, table):
    return {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}


def add_columns(c, table, **specs):
    present = columns(c, table)
    for name, spec in specs.items():
        if name not in present:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {spec}")


def script(c, sql):
    """Como executescript, pero sin cerrar la transacción de la migración."""
    statement = ""
    for line in sql.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            c.execute(statement)
            statement = ""
    if statement.strip():
        raise ValueError("Migración incompleta")


def m1_original(c):
    """Esquema de la primera versión. Idempotente para adoptar instalaciones existentes."""
    script(
        c,
        """
    CREATE TABLE IF NOT EXISTS owner(id INTEGER PRIMARY KEY, salt BLOB, password BLOB);
    CREATE TABLE IF NOT EXISTS brands(id INTEGER PRIMARY KEY, name TEXT UNIQUE, digest TEXT UNIQUE);
    CREATE TABLE IF NOT EXISTS google_clients(brand INTEGER PRIMARY KEY, config BLOB NOT NULL);
    CREATE TABLE IF NOT EXISTS social_clients(brand INTEGER, provider TEXT, config BLOB NOT NULL,
        PRIMARY KEY(brand,provider));
    CREATE TABLE IF NOT EXISTS accounts(id INTEGER PRIMARY KEY, brand INTEGER, network TEXT,
        label TEXT, remote TEXT, token BLOB, UNIQUE(brand,network,remote));
    CREATE TABLE IF NOT EXISTS videos(id TEXT PRIMARY KEY, brand INTEGER, name TEXT,
        duration REAL, width INTEGER, height INTEGER);
    CREATE TABLE IF NOT EXISTS posts(id INTEGER PRIMARY KEY, brand INTEGER, video TEXT,
        account INTEGER, title TEXT, description TEXT, status TEXT, revision INTEGER,
        result TEXT DEFAULT '', UNIQUE(video,account));
    """,
    )
    fresh = "purpose" not in columns(c, "brands")
    add_columns(
        c,
        "brands",
        purpose="TEXT NOT NULL DEFAULT ''",
        networks="TEXT",
        priority="INTEGER NOT NULL DEFAULT 0",
    )
    if fresh:
        for name, purpose in INITIAL_BRANDS:
            if not c.execute(
                "SELECT 1 FROM brands WHERE name=? COLLATE NOCASE", (name,)
            ).fetchone():
                c.execute(
                    "INSERT INTO brands(name,purpose) VALUES(?,?)", (name, purpose)
                )
    c.execute("UPDATE brands SET priority=1 WHERE name='Xapiensys' COLLATE NOCASE")


SEED_PROFILES = {
    "Xapiensys": {
        "color": "#6d5dfc",
        "description": "Marca comercial de productos, servicios y soluciones tecnológicas: inteligencia artificial y automatizaciones.",
        "goals": "Conseguir clientes, generar autoridad, captar interesados y aumentar conversiones.",
        "tone": "Profesional, moderno, tecnológico y persuasivo.",
        "language": "es",
        "intent": "ventas",
    },
    "Jinfax": {
        "color": "#f97352",
        "description": "Marca personal: crecimiento, entretenimiento, opiniones y experiencias.",
        "goals": "Construir comunidad y conexión con la audiencia.",
        "tone": "Humano, auténtico, cercano y natural.",
        "language": "es",
        "intent": "comunidad",
    },
}


def m2_platform(c):
    add_columns(
        c,
        "brands",
        profile="TEXT NOT NULL DEFAULT '{}'",
        automation="TEXT NOT NULL DEFAULT '{}'",
        ai="TEXT NOT NULL DEFAULT '{}'",
        logo="TEXT",
        archived="INTEGER NOT NULL DEFAULT 0",
    )
    for name, profile in SEED_PROFILES.items():
        c.execute(
            "UPDATE brands SET profile=? WHERE name=? COLLATE NOCASE AND profile='{}'",
            (json.dumps(profile, ensure_ascii=False), name),
        )
    # Los sistemas iniciales usan las cuatro redes principales más la segunda fase opcional.
    c.execute("UPDATE brands SET networks=NULL")
    c.execute(
        "INSERT OR IGNORE INTO social_clients(brand,provider,config) SELECT brand,'youtube',config FROM google_clients"
    )
    add_columns(
        c,
        "accounts",
        agent_token="BLOB",
        avatar="TEXT",
        handle="TEXT",
        scopes="TEXT NOT NULL DEFAULT '[]'",
        status="TEXT NOT NULL DEFAULT 'linked'",
        status_detail="TEXT NOT NULL DEFAULT ''",
        checked_at="REAL",
        expires_at="REAL",
        created_at="REAL",
        followers="INTEGER",
    )
    add_columns(
        c,
        "videos",
        kind="TEXT NOT NULL DEFAULT 'video'",
        path="TEXT",
        sha256="TEXT",
        size="INTEGER",
        info="TEXT NOT NULL DEFAULT '{}'",
        parent="TEXT",
        recipe="TEXT",
        folder="TEXT NOT NULL DEFAULT ''",
        tags="TEXT NOT NULL DEFAULT '[]'",
        created_at="REAL",
    )
    c.execute("UPDATE videos SET path=id||'.mp4' WHERE path IS NULL")
    add_columns(
        c,
        "posts",
        hashtags="TEXT NOT NULL DEFAULT ''",
        options="TEXT NOT NULL DEFAULT '{}'",
        approval="INTEGER",
        scheduled_at="REAL",
        scheduled_by="TEXT",
        requested_by="TEXT",
        author="TEXT NOT NULL DEFAULT 'owner'",
        provider_id="TEXT",
        permalink="TEXT",
        created_at="REAL",
        updated_at="REAL",
        published_at="REAL",
    )
    # Una aprobación antigua no registraba archivo ni opciones: se pide revisar de nuevo.
    c.execute("UPDATE posts SET status='review' WHERE status='approved'")
    c.execute("UPDATE posts SET status='unknown' WHERE status='sending'")
    script(
        c,
        """
    CREATE TABLE post_versions(post INTEGER, revision INTEGER, title TEXT, description TEXT,
        hashtags TEXT, options TEXT, author TEXT, at REAL, PRIMARY KEY(post,revision));
    CREATE TABLE approvals(id INTEGER PRIMARY KEY, brand INTEGER NOT NULL, post INTEGER NOT NULL,
        revision INTEGER NOT NULL, account INTEGER NOT NULL, network TEXT NOT NULL, remote TEXT NOT NULL,
        video TEXT NOT NULL, sha256 TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL,
        hashtags TEXT NOT NULL, options TEXT NOT NULL, content_hash TEXT NOT NULL,
        approved_by TEXT NOT NULL CHECK(approved_by='owner'), approved_at REAL NOT NULL, revoked_at REAL);
    CREATE INDEX approvals_post ON approvals(post);
    CREATE TABLE attempts(id INTEGER PRIMARY KEY, brand INTEGER, post INTEGER, approval INTEGER, actor TEXT,
        phase TEXT NOT NULL DEFAULT 'start', refs BLOB, started_at REAL, finished_at REAL,
        outcome TEXT, detail TEXT NOT NULL DEFAULT '');
    CREATE INDEX attempts_post ON attempts(post);
    CREATE TABLE jobs(id INTEGER PRIMARY KEY, brand INTEGER, kind TEXT NOT NULL, ref TEXT NOT NULL DEFAULT '',
        payload TEXT NOT NULL DEFAULT '{}', state TEXT NOT NULL DEFAULT 'queued', run_at REAL NOT NULL,
        attempts INTEGER NOT NULL DEFAULT 0, progress REAL NOT NULL DEFAULT 0, message TEXT NOT NULL DEFAULT '',
        created_at REAL, finished_at REAL);
    CREATE UNIQUE INDEX jobs_active ON jobs(kind,ref) WHERE state IN ('queued','running');
    CREATE INDEX jobs_due ON jobs(state,run_at);
    CREATE TABLE lease(id INTEGER PRIMARY KEY CHECK(id=1), holder TEXT, expires REAL);
    CREATE TABLE notifications(id INTEGER PRIMARY KEY, brand INTEGER, level TEXT, title TEXT, body TEXT,
        link TEXT, at REAL, seen INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE audit(id INTEGER PRIMARY KEY, at REAL, brand INTEGER, actor TEXT, action TEXT, target TEXT, detail TEXT);
    CREATE INDEX audit_brand ON audit(brand,id);
    CREATE TABLE sessions(digest TEXT PRIMARY KEY, created REAL, expires REAL, agent TEXT);
    CREATE TABLE mcp_keys(id INTEGER PRIMARY KEY, brand INTEGER NOT NULL, name TEXT NOT NULL, digest TEXT UNIQUE NOT NULL,
        scopes TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'key', client TEXT, refresh TEXT UNIQUE,
        created_at REAL, expires_at REAL, refresh_expires REAL, last_used REAL, revoked_at REAL);
    CREATE TABLE oauth_clients(id TEXT PRIMARY KEY, name TEXT, redirects TEXT NOT NULL, created_at REAL);
    CREATE TABLE oauth_codes(digest TEXT PRIMARY KEY, client TEXT, redirect TEXT, challenge TEXT, resource TEXT,
        brand INTEGER, scopes TEXT, expires REAL);
    CREATE TABLE ai_providers(id INTEGER PRIMARY KEY, brand INTEGER NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL,
        base_url TEXT NOT NULL DEFAULT '', secret BLOB, model TEXT NOT NULL DEFAULT '', created_at REAL);
    CREATE TABLE ai_usage(id INTEGER PRIMARY KEY, brand INTEGER, at REAL, provider TEXT, model TEXT, task TEXT,
        input INTEGER, output INTEGER, cost REAL);
    CREATE TABLE analyses(brand INTEGER NOT NULL, sha256 TEXT NOT NULL, stage TEXT NOT NULL, variant TEXT NOT NULL,
        data TEXT NOT NULL, source TEXT NOT NULL, at REAL, PRIMARY KEY(brand,sha256,stage));
    CREATE TABLE proposals(id INTEGER PRIMARY KEY, brand INTEGER NOT NULL, video TEXT NOT NULL, network TEXT NOT NULL,
        data TEXT NOT NULL, source TEXT, at REAL);
    CREATE INDEX proposals_video ON proposals(brand,video,network);
    CREATE TABLE metrics(id INTEGER PRIMARY KEY, brand INTEGER NOT NULL, post INTEGER NOT NULL, at REAL NOT NULL,
        views INTEGER, likes INTEGER, comments INTEGER, shares INTEGER, saves INTEGER, reach INTEGER,
        avg_watch REAL, retention REAL, raw TEXT NOT NULL DEFAULT '{}');
    CREATE INDEX metrics_post ON metrics(post,at);

    CREATE TRIGGER posts_same_brand BEFORE INSERT ON posts
    WHEN NOT EXISTS(SELECT 1 FROM accounts WHERE id=NEW.account AND brand=NEW.brand)
      OR NOT EXISTS(SELECT 1 FROM videos WHERE id=NEW.video AND brand=NEW.brand)
    BEGIN SELECT RAISE(ABORT,'cuenta o video de otro sistema'); END;

    CREATE TRIGGER posts_start_unapproved BEFORE INSERT ON posts
    WHEN NEW.status NOT IN ('draft','review')
    BEGIN SELECT RAISE(ABORT,'una publicación nueva empieza sin aprobar'); END;

    CREATE TRIGGER posts_fixed_target BEFORE UPDATE OF brand,video,account ON posts
    WHEN NEW.brand IS NOT OLD.brand OR NEW.video IS NOT OLD.video OR NEW.account IS NOT OLD.account
    BEGIN SELECT RAISE(ABORT,'el destino no se puede cambiar'); END;

    CREATE TRIGGER posts_edit_drops_approval BEFORE UPDATE ON posts
    WHEN (NEW.title IS NOT OLD.title OR NEW.description IS NOT OLD.description
      OR NEW.hashtags IS NOT OLD.hashtags OR NEW.options IS NOT OLD.options)
      AND NEW.status NOT IN ('draft','review')
    BEGIN SELECT RAISE(ABORT,'editar retira la aprobación'); END;

    CREATE TRIGGER posts_need_approval BEFORE UPDATE OF status ON posts
    WHEN NEW.status IN ('approved','scheduled','queued','sending') AND NOT EXISTS(
      SELECT 1 FROM approvals a JOIN accounts c ON c.id=a.account JOIN videos v ON v.id=a.video
      WHERE a.id=NEW.approval AND a.post=NEW.id AND a.revoked_at IS NULL
      AND a.brand=NEW.brand AND a.account=NEW.account AND a.video=NEW.video
      AND a.title=NEW.title AND a.description=NEW.description AND a.hashtags=NEW.hashtags
      AND a.options=NEW.options AND a.network=c.network AND a.remote=c.remote AND a.sha256=v.sha256)
    BEGIN SELECT RAISE(ABORT,'falta la aprobación del propietario'); END;

    CREATE TRIGGER posts_no_resend BEFORE UPDATE OF status ON posts
    WHEN NEW.status IS NOT OLD.status AND (OLD.status IN ('sent','simulated')
      OR (OLD.status='inbox' AND NEW.status<>'sent'))
    BEGIN SELECT RAISE(ABORT,'ya se publicó'); END;

    CREATE TRIGGER approvals_immutable BEFORE UPDATE ON approvals
    WHEN OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL OR NEW.id IS NOT OLD.id OR NEW.brand IS NOT OLD.brand
      OR NEW.post IS NOT OLD.post OR NEW.account IS NOT OLD.account OR NEW.network IS NOT OLD.network
      OR NEW.remote IS NOT OLD.remote OR NEW.video IS NOT OLD.video OR NEW.sha256 IS NOT OLD.sha256
      OR NEW.title IS NOT OLD.title OR NEW.description IS NOT OLD.description OR NEW.hashtags IS NOT OLD.hashtags
      OR NEW.options IS NOT OLD.options OR NEW.revision IS NOT OLD.revision OR NEW.approved_by IS NOT OLD.approved_by
    BEGIN SELECT RAISE(ABORT,'una aprobación solo se puede retirar'); END;

    CREATE TRIGGER audit_append_only BEFORE UPDATE ON audit
    BEGIN SELECT RAISE(ABORT,'el registro no se edita'); END;
    """,
    )
    # Las claves MCP originales siguen funcionando con los permisos que ya tenían.
    c.execute(
        """INSERT INTO mcp_keys(brand,name,digest,scopes,created_at)
        SELECT id,'Clave original',digest,'["leer","subir","analizar","proponer","publicar"]',? FROM brands
        WHERE digest IS NOT NULL""",
        (time.time(),),
    )


MIGRATIONS = [m1_original, m2_platform]


def init():
    settings.root.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = settings.root / "master.key"
    if not key.exists():
        # Nunca crear otra clave si ya hay una base: dejaría ilegibles los tokens.
        if (settings.root / "studio.sqlite").exists():
            raise RuntimeError(
                "Falta master.key junto a studio.sqlite. Restaura la clave original."
            )
        with open(
            os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
        ) as f:
            f.write(Fernet.generate_key())
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        version = c.execute("PRAGMA user_version").fetchone()[0]
        existing = c.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
    if version > len(MIGRATIONS):
        raise RuntimeError(
            "La base pertenece a una versión más nueva de PublicadorX. Actualiza el programa."
        )
    if existing and version < len(MIGRATIONS):
        from .backup import snapshot

        snapshot("antes-de-migrar")
    for number, migrate in enumerate(MIGRATIONS[version:], version + 1):
        with db(write=True) as c:
            if c.execute("PRAGMA user_version").fetchone()[0] >= number:
                continue
            migrate(c)
            c.execute(f"PRAGMA user_version={number}")
    # Completa huella y formato de los videos heredados, necesarios para aprobarlos.
    from .media import file_hash, probe

    with db() as c:
        pending = rows(c, "SELECT id,path FROM videos WHERE sha256 IS NULL")
    for v in pending:
        path = settings.root / v["path"]
        if path.is_file():
            sha, size = file_hash(path), path.stat().st_size
            info = json.dumps(probe(path)["info"])
            with db(write=True) as c:
                c.execute(
                    "UPDATE videos SET sha256=?,size=?,info=? WHERE id=?",
                    (sha, size, info, v["id"]),
                )
