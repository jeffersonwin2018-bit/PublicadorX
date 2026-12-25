import hashlib
import json
import math
import os
import sqlite3
import subprocess
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

import social
import youtube

ROOT = Path(os.getenv("PX_DATA", Path(__file__).parent / ".data")).resolve()
ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
LIMIT = 250 * 1024**2
INITIAL_BRANDS = (("Jinfax", "Contenido personal"), ("Xapiensys", "Ventas"))
NETWORKS = ["Instagram", "Facebook", "YouTube", "TikTok", "X", "LinkedIn"]


@contextmanager
def db():
    con = sqlite3.connect(ROOT / "studio.sqlite", timeout=10)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def init():
    key = ROOT / "master.key"
    if not key.exists():
        with key.open("xb") as f:
            f.write(Fernet.generate_key())
    with db() as c:
        c.executescript("""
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
        """)

        # Seed the two workspaces once, including on a pre-existing empty install.
        c.execute("BEGIN IMMEDIATE")
        if "purpose" not in [
            row["name"] for row in c.execute("PRAGMA table_info(brands)")
        ]:
            c.execute("ALTER TABLE brands ADD COLUMN purpose TEXT NOT NULL DEFAULT ''")
            for name, purpose in INITIAL_BRANDS:
                if not c.execute(
                    "SELECT 1 FROM brands WHERE name=? COLLATE NOCASE", (name,)
                ).fetchone():
                    c.execute(
                        "INSERT INTO brands(name,purpose) VALUES(?,?)", (name, purpose)
                    )

        if "networks" not in [
            r["name"] for r in c.execute("PRAGMA table_info(brands)")
        ]:
            c.execute("ALTER TABLE brands ADD COLUMN networks TEXT")
            c.execute(
                "ALTER TABLE brands ADD COLUMN priority INTEGER NOT NULL DEFAULT 0"
            )
            c.execute(
                "UPDATE brands SET networks=?, priority=1 WHERE name=? COLLATE NOCASE",
                (
                    json.dumps(["Facebook", "Instagram", "TikTok", "YouTube"]),
                    "Xapiensys",
                ),
            )

        c.execute(
            "UPDATE brands SET networks=? WHERE name='Jinfax' COLLATE NOCASE AND networks IS NULL",
            (json.dumps(["Facebook", "Instagram", "TikTok", "YouTube"]),),
        )


def meta_public():
    path = ROOT / "meta-public.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text())
    return {k: data[k] for k in ("key", "config_id") if str(data.get(k, "")).isdigit()}


def vault():
    return Fernet((ROOT / "master.key").read_bytes())


def google_client(brand):
    with db() as c:
        row = c.execute(
            "SELECT config FROM google_clients WHERE brand=?", (brand,)
        ).fetchone()
    return json.loads(vault().decrypt(row["config"])) if row else None


def set_google_client(brand, client):
    encrypted = vault().encrypt(json.dumps(client).encode())
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        one(c, "SELECT id FROM brands WHERE id=?", brand)
        if c.execute(
            "SELECT 1 FROM accounts WHERE brand=? AND network='YouTube' AND token IS NOT NULL",
            (brand,),
        ).fetchone():
            raise HTTPException(
                409, "Ya hay un canal vinculado. Conserva su cliente de Google."
            )
        c.execute(
            """INSERT INTO google_clients(brand,config) VALUES(?,?)
            ON CONFLICT(brand) DO UPDATE SET config=excluded.config""",
            (brand, encrypted),
        )


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def one(c, sql, *args):
    row = c.execute(sql, args).fetchone()
    if not row:
        raise HTTPException(404, "No se encontró en esta marca.")
    return dict(row)


def clean(s, limit):
    if not s.strip() or len(s.strip()) > limit:
        raise HTTPException(422, f"Escribe entre 1 y {limit} caracteres.")
    return s.strip()


def social_client(brand, provider):
    with db() as c:
        row = c.execute(
            "SELECT config FROM social_clients WHERE brand=? AND provider=?",
            (brand, provider),
        ).fetchone()
    return json.loads(vault().decrypt(row["config"])) if row else None


def set_social_client(brand, provider, key, secret, config_id=""):
    if provider not in social.SCOPES:
        raise HTTPException(404, "Proveedor desconocido.")
    key = clean(key, 150)
    secret = clean(secret, 300)
    if provider == "meta" and not key.isdigit():
        raise HTTPException(422, "El ID de aplicación de Meta debe ser numérico.")
    client = {"key": key, "secret": secret}
    if config_id.strip():
        if (
            provider != "meta"
            or not clean(config_id, 100).isascii()
            or not config_id.strip().isdigit()
        ):
            raise HTTPException(
                422, "El ID de configuración de Meta debe ser numérico."
            )
        client["config_id"] = config_id.strip()
    encrypted = vault().encrypt(json.dumps(client).encode())
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        one(c, "SELECT id FROM brands WHERE id=?", brand)
        networks = (
            ("Facebook", "Instagram") if provider == "meta" else ("TikTok", "TikTok")
        )
        if c.execute(
            "SELECT 1 FROM accounts WHERE brand=? AND network IN (?,?) AND token IS NOT NULL",
            (brand, *networks),
        ).fetchone():
            raise HTTPException(
                409, "Ya hay una cuenta vinculada. Conserva ese cliente."
            )
        c.execute(
            """INSERT INTO social_clients(brand,provider,config) VALUES(?,?,?)
                 ON CONFLICT(brand,provider) DO UPDATE SET config=excluded.config""",
            (brand, provider, encrypted),
        )


def add_account(brand, network, label, remote=None, refresh=None):
    add_accounts(brand, [(network, label, remote, refresh)])


def add_accounts(brand, accounts, provider=None, client=None):
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        settings = one(c, "SELECT networks FROM brands WHERE id=?", brand)
        enabled = json.loads(settings["networks"]) if settings["networks"] else NETWORKS
        if provider:
            active = (
                google_client(brand)
                if provider == "youtube"
                else social_client(brand, provider)
            )
            if active != client or not active:
                raise HTTPException(409, "Cambió la aplicación. Vuelve a autorizar.")
        for network, label, remote, refresh in accounts:
            if network not in enabled or bool(remote) != bool(refresh):
                raise HTTPException(422, "Cuenta inválida.")
            if (
                remote
                and c.execute(
                    "SELECT 1 FROM accounts WHERE network=? AND remote=? AND brand<>? AND token IS NOT NULL",
                    (network, remote, brand),
                ).fetchone()
            ):
                raise HTTPException(
                    409,
                    f"Esa cuenta de {network} ya pertenece a otro sistema. Autoriza otra cuenta.",
                )
            label = clean(label, 150)
            c.execute(
                """INSERT INTO accounts(brand, network, label, remote, token) VALUES(?,?,?,?,?)
                ON CONFLICT(brand,network,remote) DO UPDATE SET label=excluded.label, token=excluded.token""",
                (
                    brand,
                    network,
                    label,
                    remote or "demo:" + label.lower(),
                    vault().encrypt(refresh.encode()) if refresh else None,
                ),
            )


def state(brand):
    with db() as c:
        info = one(c, "SELECT id,name,purpose,networks FROM brands WHERE id=?", brand)
        info["networks"] = (
            json.loads(info["networks"]) if info["networks"] else NETWORKS
        )
        for table, fields in [
            ("accounts", "id,network,label,remote,token IS NULL AS demo"),
            ("videos", "id,name,duration,width,height"),
            ("posts", "id,video,account,title,description,status,revision,result"),
        ]:
            info[table] = [
                dict(r)
                for r in c.execute(
                    f"SELECT {fields} FROM {table} WHERE brand=? ORDER BY rowid DESC",
                    (brand,),
                )
            ]
        return info


def video_path(brand, video):
    with db() as c:
        one(c, "SELECT id FROM videos WHERE brand=? AND id=?", brand, video)
    return ROOT / (video + ".mp4")


def ingest(brand, name, stream):
    with db() as c:
        one(c, "SELECT id FROM brands WHERE id=?", brand)
    uid = uuid4().hex
    dest = ROOT / (uid + ".mp4")
    try:
        with dest.open("xb") as f:
            while chunk := stream.read(1024**2):
                if f.tell() + len(chunk) > LIMIT:
                    raise HTTPException(413, "Máximo 250 MiB.")
                f.write(chunk)
        data = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file",
                    "-f",
                    "mov",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "format=duration:stream=width,height,codec_name",
                    "-of",
                    "json",
                    str(dest),
                ],
                timeout=15,
                stderr=subprocess.DEVNULL,
            )
        )
        v = data["streams"][0]
        duration = float(data["format"]["duration"])
        if not (
            math.isfinite(duration)
            and duration > 0
            and v["codec_name"] == "h264"
            and 0 < v["width"] * v["height"] <= 4096 * 4096
        ):
            raise ValueError
        with db() as c:
            c.execute(
                "INSERT INTO videos VALUES(?,?,?,?,?,?)",
                (uid, brand, clean(name, 200), duration, v["width"], v["height"]),
            )
        return uid
    except Exception as e:
        dest.unlink(missing_ok=True)
        if isinstance(
            e, (ValueError, KeyError, IndexError, subprocess.SubprocessError)
        ):
            raise HTTPException(422, "Usa un video MP4 H.264 válido.") from e
        raise


def frame(brand, video, second):
    path = video_path(brand, video)
    try:
        jpg = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-threads",
                "2",
                "-protocol_whitelist",
                "file",
                "-ss",
                str(second),
                "-f",
                "mov",
                "-i",
                str(path),
                "-frames:v",
                "1",
                "-vf",
                "scale=480:480:force_original_aspect_ratio=decrease",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "-",
            ],
            timeout=20,
            stderr=subprocess.DEVNULL,
        )
        if jpg:
            return jpg
    except subprocess.SubprocessError:
        pass
    raise HTTPException(422, "No se pudo extraer ese fotograma.")


def draft(brand, video, account, title, description, revision=0):
    title, description = clean(title, 100), clean(description, 5000)
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        one(c, "SELECT id FROM videos WHERE brand=? AND id=?", brand, video)
        a = one(
            c, "SELECT network FROM accounts WHERE brand=? AND id=?", brand, account
        )
        limit = {"X": 280, "Instagram": 2200, "LinkedIn": 3000, "TikTok": 2200}.get(
            a["network"]
        )
        if limit and len(title + "\n\n" + description) > limit:
            raise HTTPException(
                422, f"Máximo {limit} caracteres en total para esta red."
            )
        if a["network"] == "YouTube" and (
            len(description.encode()) > 5000
            or any(x in title + description for x in "<>")
        ):
            raise HTTPException(
                422, "YouTube admite 5000 bytes de descripción y no permite < ni >."
            )
        if revision == 0:
            row = c.execute(
                """INSERT INTO posts(brand,video,account,title,description,status,revision)
                VALUES(?,?,?,?,?,'draft',1) ON CONFLICT(video,account) DO NOTHING RETURNING id,revision""",
                (brand, video, account, title, description),
            ).fetchone()
        else:
            row = c.execute(
                """UPDATE posts SET title=?,description=?,revision=revision+1,status='draft'
                WHERE brand=? AND video=? AND account=? AND revision=? AND status IN ('draft','approved')
                RETURNING id,revision""",
                (title, description, brand, video, account, revision),
            ).fetchone()
        if not row:
            raise HTTPException(
                409, "La versión cambió o ya se envió. Actualiza la página."
            )
        return dict(row)


def approval(brand, post, revision, approve):
    before, after = ("draft", "approved") if approve else ("approved", "draft")
    with db() as c:
        if not c.execute(
            """UPDATE posts SET status=?,revision=revision+1
            WHERE brand=? AND id=? AND revision=? AND status=?""",
            (after, brand, post, revision, before),
        ).rowcount:
            raise HTTPException(
                409, "La versión cambió. Revisa el contenido actualizado."
            )


def refresh_tiktok(brand, p, token):
    credentials = social.tiktok_token(
        social_client(brand, "tiktok"),
        grant_type="refresh_token",
        refresh_token=token,
    )
    if credentials["open_id"] != p["remote"]:
        raise ValueError("Cambió la cuenta de TikTok.")
    with db() as c:
        if not c.execute(
            """UPDATE accounts SET token=? WHERE brand=? AND id=? AND token=?""",
            (
                vault().encrypt(credentials["refresh_token"].encode()),
                brand,
                p["account"],
                p["token"],
            ),
        ).rowcount:
            raise ValueError("Cambió el acceso a la cuenta.")
    return credentials["access_token"]


def verify_account(brand, account):
    with db() as c:
        a = one(
            c,
            "SELECT id AS account, network, token, remote FROM accounts WHERE id=? AND brand=? AND token IS NOT NULL",
            account,
            brand,
        )
    try:
        token = vault().decrypt(a["token"]).decode()
        if a["network"] == "YouTube":
            access = youtube.token(
                google_client(brand), grant_type="refresh_token", refresh_token=token
            )["access_token"]
            if youtube.channel(access)[0] != a["remote"]:
                raise ValueError("El canal cambió.")
        elif a["network"] == "TikTok":
            refresh_tiktok(brand, a, token)
        else:
            social.verify_meta(a["network"], token, a["remote"])
    except (httpx.HTTPError, ValueError, KeyError, OSError, TypeError, InvalidToken):
        raise HTTPException(
            502,
            "No se pudo confirmar la identidad. Comprueba los permisos y vuelve a vincular la cuenta.",
        ) from None
    return {"verified": True, "network": a["network"], "remote": a["remote"]}


def publish(brand, post, revision):
    # Claim exactly one approved revision before making any network request.
    with db() as c:
        if not c.execute(
            """UPDATE posts SET status='sending' WHERE brand=? AND id=?
                AND status='approved' AND revision=?""",
            (brand, post, revision),
        ).rowcount:
            raise HTTPException(409, "Falta aprobación de esta versión o ya se envió.")
        p = one(
            c,
            """SELECT p.*,a.network,a.token,a.remote FROM posts p JOIN accounts a ON
                p.account=a.id AND p.brand=a.brand WHERE p.id=?""",
            post,
        )
    status, result = "simulated", "Simulación sin envío"
    if p["token"]:
        try:
            token = vault().decrypt(p["token"]).decode()
            path = video_path(brand, p["video"])
            status = "sent"
            if p["network"] == "YouTube":
                result = youtube.upload(
                    token,
                    p["remote"],
                    path,
                    p["title"],
                    p["description"],
                    google_client(brand),
                )
            elif p["network"] == "TikTok":
                access = refresh_tiktok(brand, p, token)
                result = social.tiktok_inbox(access, path)
                status = "inbox"
            else:
                result = social.meta_upload(
                    p["network"], token, p["remote"], path, p["title"], p["description"]
                )
        except (
            httpx.HTTPError,
            ValueError,
            KeyError,
            OSError,
            TypeError,
            InvalidToken,
        ):
            # A timeout may happen after the provider accepted the upload.
            status, result = (
                "unknown",
                "Verifica el canal antes de intentar otro envío.",
            )
    with db() as c:
        c.execute(
            "UPDATE posts SET status=?, result=? WHERE id=?", (status, result, post)
        )
    return {"status": status, "result": result}
