"""Credenciales MCP: independientes por sistema, revocables y con permisos."""

import json
import secrets
import time

from fastapi import HTTPException

from .db import db, one, rows
from .media import text
from .security import audit, digest

SCOPES = {
    "leer": "Ver biblioteca, textos, calendario y estado",
    "subir": "Subir y preparar videos",
    "analizar": "Analizar videos y guardar análisis o transcripciones",
    "proponer": "Crear y editar borradores, siempre sujetos a tu aprobación",
    "publicar": "Enviar contenido que ya aprobaste",
    "programar": "Programar contenido que ya aprobaste",
    "metricas": "Consultar resultados y recomendaciones",
}
ACCESS, REFRESH = 3600, 30 * 86400


def clean_scopes(scopes):
    valid = [s for s in SCOPES if s in scopes]
    if not valid or len(valid) != len(set(scopes)):
        raise HTTPException(422, "Elige al menos un permiso válido.")
    return valid


def create(brand, name, scopes):
    """El valor de la clave se muestra una sola vez; en la base solo queda su huella."""
    key = "px_" + secrets.token_urlsafe(36)
    with db(write=True) as c:
        one(c, "SELECT id FROM brands WHERE id=? AND archived=0", brand)
        kid = c.execute(
            "INSERT INTO mcp_keys(brand,name,digest,scopes,created_at) VALUES(?,?,?,?,?)",
            (
                brand,
                text(name, 60, "Nombre"),
                digest(key),
                json.dumps(clean_scopes(scopes)),
                time.time(),
            ),
        ).lastrowid
        audit("owner", "mcp.crear", brand, name, ", ".join(scopes), c=c)
    return {"id": kid, "key": key}


def revoke(brand, key):
    with db(write=True) as c:
        k = one(c, "SELECT name FROM mcp_keys WHERE brand=? AND id=?", brand, key)
        c.execute(
            "UPDATE mcp_keys SET revoked_at=? WHERE id=? AND revoked_at IS NULL",
            (time.time(), key),
        )
        audit("owner", "mcp.revocar", brand, k["name"], c=c)


def listing(brand):
    with db() as c:
        items = rows(
            c,
            """SELECT id,name,scopes,kind,created_at,last_used,expires_at,refresh_expires,revoked_at FROM mcp_keys
            WHERE brand=? AND (revoked_at IS NULL OR revoked_at>?) ORDER BY revoked_at IS NOT NULL,id DESC""",
            brand,
            time.time() - 7 * 86400,
        )
    for k in items:
        k["scopes"] = json.loads(k["scopes"])
    return items


def authenticate(header):
    """Devuelve la credencial vigente o None. Se consulta en cada llamada: revocar es inmediato."""
    scheme, _, token = (header or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    now = time.time()
    with db() as c:
        row = c.execute(
            """SELECT k.* FROM mcp_keys k JOIN brands b ON b.id=k.brand AND b.archived=0
            WHERE k.digest=? AND k.revoked_at IS NULL AND (k.expires_at IS NULL OR k.expires_at>?)""",
            (digest(token), now),
        ).fetchone()
    if not row:
        return None
    k = dict(row)
    if (k["last_used"] or 0) < now - 60:
        with db(write=True) as c:
            c.execute("UPDATE mcp_keys SET last_used=? WHERE id=?", (now, k["id"]))
    return {
        "id": k["id"],
        "brand": k["brand"],
        "actor": "mcp:" + k["name"],
        "scopes": json.loads(k["scopes"]),
    }
