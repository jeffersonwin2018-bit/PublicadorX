"""Stateless HTTP MCP. Resolve brand from the bearer on every invocation."""

import base64
import secrets
from typing import Annotated, Any

from fastapi import HTTPException
from mcp.server.fastmcp import Context, FastMCP, Image
from pydantic import Field
from starlette.concurrency import run_in_threadpool

import core

mcp = FastMCP(
    "PublicadorX",
    stateless_http=True,
    streamable_http_path="/",
    instructions="Consulta la marca y su objetivo (purpose). Revisa el video y adapta los textos a ese objetivo y a cada cuenta. Solo el propietario puede aprobar en la web.",
)


def brand_for(auth):
    if not auth.startswith("Bearer "):
        return None
    with core.db() as c:
        row = c.execute(
            "SELECT id FROM brands WHERE digest=?", (core.digest(auth[7:]),)
        ).fetchone()
        return row[0] if row else None


def current(ctx):
    brand = brand_for(ctx.request_context.request.headers.get("authorization", ""))
    if not brand:
        raise HTTPException(401, "Clave de marca inválida")
    return brand


@mcp.tool()
def consultar_marca(ctx: Context) -> dict[str, Any]:
    """Lista las cuentas, videos, publicaciones y revisiones de la marca autorizada. demo=1 nunca envía."""
    return core.state(current(ctx))


@mcp.tool()
def subir_bloque(
    ctx: Context,
    datos_base64: str,
    nombre: str,
    offset: int = 0,
    carga: str = "",
    ultimo: bool = True,
) -> dict[str, Any]:
    """Carga MP4 H.264 en bloques de hasta 2 MiB. Reutiliza carga y offset devueltos hasta ultimo=true."""
    brand = current(ctx)
    block = base64.b64decode(datos_base64, validate=True)
    if not 0 < len(block) <= 2 * 1024**2 or offset + len(block) > core.LIMIT:
        raise ValueError("Tamaño de bloque o video inválido")
    directory = core.ROOT / f"chunks-{brand}"
    directory.mkdir(exist_ok=True)
    if carga and (
        len(carga) != 32 or not all(ch in "0123456789abcdef" for ch in carga)
    ):
        raise ValueError("Carga inválida")
    uid = carga or secrets.token_hex(16)
    path = directory / uid
    with core.db() as c:
        c.execute("BEGIN IMMEDIATE")
        with path.open("r+b" if carga else "xb") as f:
            if f.seek(0, 2) != offset:
                raise ValueError("Offset incorrecto")
            f.write(block)
        if ultimo:
            path = path.rename(directory / (uid + ".complete"))
    if not ultimo:
        return {"carga": uid, "offset": offset + len(block)}
    try:
        with path.open("rb") as f:
            return {"video": core.ingest(brand, nombre, f)}
    finally:
        path.unlink(missing_ok=True)


@mcp.tool()
async def ver_fotograma(
    ctx: Context, video: str, segundo: Annotated[float, Field(ge=0)]
) -> Image:
    """Observa el reel en distintos segundos antes de proponer textos. No incluye audio."""
    return Image(
        data=await run_in_threadpool(core.frame, current(ctx), video, segundo),
        format="jpeg",
    )


@mcp.tool()
def proponer_texto(
    ctx: Context,
    video: str,
    cuenta: int,
    titulo: str,
    descripcion: str,
    revision: int = 0,
) -> dict[str, Any]:
    """Crea (revision=0) o edita el texto para una cuenta. Editar retira la aprobación anterior."""
    return core.draft(current(ctx), video, cuenta, titulo, descripcion, revision)


@mcp.tool()
async def publicar_aprobado(
    ctx: Context, publicacion: int, revision: int
) -> dict[str, Any]:
    """Envía solo la revisión aprobada desde la web. TikTok solo recibe el video en su bandeja. El propietario completa el texto y publica en TikTok."""
    return await run_in_threadpool(core.publish, current(ctx), publicacion, revision)
