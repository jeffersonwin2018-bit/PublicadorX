"""Cifrado, contraseña del propietario, sesiones persistentes y registro de auditoría."""

import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict, deque

from cryptography.fernet import Fernet
from fastapi import HTTPException

from .config import settings
from .db import db

SESSION = 12 * 3600


def vault():
    return Fernet((settings.root / "master.key").read_bytes())


def seal(value):
    return vault().encrypt(json.dumps(value).encode())


def unseal(blob):
    """Lee el formato JSON actual y los tokens de texto de la primera versión."""
    raw = vault().decrypt(blob).decode()
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def sign(text):
    key = (settings.root / "master.key").read_bytes()
    return hmac.new(key, b"px-link:" + text.encode(), "sha256").hexdigest()


def audit(actor, action, brand=None, target="", detail="", c=None):
    args = (time.time(), brand, actor, action, str(target), str(detail)[:500])
    sql = "INSERT INTO audit(at,brand,actor,action,target,detail) VALUES(?,?,?,?,?,?)"
    if c is not None:
        c.execute(sql, args)
    else:
        with db(write=True) as con:
            con.execute(sql, args)


def notify(brand, level, title, body="", link="", c=None):
    args = (brand, level, title, body[:500], link, time.time())
    sql = "INSERT INTO notifications(brand,level,title,body,link,at) VALUES(?,?,?,?,?,?)"
    if c is not None:
        c.execute(sql, args)
    else:
        with db(write=True) as con:
            con.execute(sql, args)


class Throttle:
    """Límite simple por origen. El servidor usa un solo proceso."""

    def __init__(self, limit, window):
        self.limit, self.window, self.hits = limit, window, defaultdict(deque)

    def check(self, key):
        q, now = self.hits[key], time.time()
        while q and q[0] < now - self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(429, "Demasiados intentos. Espera unos minutos.")

    def hit(self, key):
        if len(self.hits) > 5000:
            self.hits.clear()
        self.hits[key].append(time.time())


logins = Throttle(8, 900)


def client_ip(request):
    """Detrás de Caddy, la IP real es la última que añadió el proxy."""
    forwarded = request.headers.get("x-forwarded-for")
    if settings.trust_proxy and forwarded:
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "?"


def _derive(password, salt):
    return hashlib.scrypt(
        password.encode(), salt=salt, n=2**15, r=8, p=2, maxmem=64 * 1024**2
    )


def login(password, origin, agent="", setup=""):
    logins.check(origin)
    with db() as c:
        owner = c.execute("SELECT * FROM owner").fetchone()
    if not owner:
        # En un servidor accesible, el primer visitante no puede quedarse con el estudio.
        if settings.public_url and not settings.setup_token:
            raise HTTPException(
                403, "Define PX_SETUP_TOKEN en el servidor para crear el propietario."
            )
        if settings.setup_token and not hmac.compare_digest(
            settings.setup_token.encode(), setup.encode()
        ):
            logins.hit(origin)
            raise HTTPException(403, "Código de instalación incorrecto.")
        salt = secrets.token_bytes(16)
        key = _derive(password, salt)
        with db(write=True) as c:
            if c.execute("SELECT 1 FROM owner").fetchone():
                raise HTTPException(409, "El propietario ya existe. Inicia sesión.")
            c.execute("INSERT INTO owner VALUES(1,?,?)", (salt, key))
    elif not secrets.compare_digest(
        owner["password"], _derive(password, owner["salt"])
    ):
        logins.hit(origin)
        audit("anónimo", "acceso.fallido", detail=origin)
        raise HTTPException(401, "Contraseña incorrecta.")
    sid = secrets.token_urlsafe(32)
    with db(write=True) as c:
        c.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
        c.execute(
            "INSERT INTO sessions VALUES(?,?,?,?)",
            (digest(sid), time.time(), time.time() + SESSION, agent[:200]),
        )
        audit("owner", "acceso.inicio", detail=origin, c=c)
    return sid


def change_password(current, new, keep):
    with db() as c:
        owner = c.execute("SELECT * FROM owner").fetchone()
    if not secrets.compare_digest(owner["password"], _derive(current, owner["salt"])):
        raise HTTPException(401, "La contraseña actual no es correcta.")
    salt = secrets.token_bytes(16)
    with db(write=True) as c:
        c.execute("UPDATE owner SET salt=?,password=?", (salt, _derive(new, salt)))
        c.execute("DELETE FROM sessions WHERE digest<>?", (digest(keep),))
        audit("owner", "acceso.contraseña", c=c)


def logged(sid):
    if not sid:
        return False
    with db() as c:
        return bool(
            c.execute(
                "SELECT 1 FROM sessions WHERE digest=? AND expires>?",
                (digest(sid), time.time()),
            ).fetchone()
        )


def logout(sid):
    if sid:
        with db(write=True) as c:
            c.execute("DELETE FROM sessions WHERE digest=?", (digest(sid),))
