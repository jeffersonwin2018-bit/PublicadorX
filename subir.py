"""Cliente de carga: python subir.py video.mp4 (usa PX_MCP_KEY y, si es remoto, PX_MCP_URL)."""

import argparse
import asyncio
import base64
import os
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

LOCAL = "http://127.0.0.1:8765/mcp/"


async def upload(path: Path, key: str, url: str = LOCAL):
    size = path.stat().st_size
    if not size:
        raise ValueError("El archivo está vacío.")
    async with (
        httpx.AsyncClient(
            headers={"Authorization": "Bearer " + key},
            timeout=120,
            # En local se ignora el proxy del sistema para no sacar la clave del equipo.
            trust_env=not url.startswith("http://127.0.0.1"),
        ) as client,
        streamable_http_client(url, http_client=client) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        cursor = {}
        with path.open("rb") as f:
            while block := f.read(1024**2):
                result = await session.call_tool(
                    "subir_bloque",
                    {
                        "datos_base64": base64.b64encode(block).decode("ascii"),
                        "nombre": path.name,
                        "ultimo": f.tell() == size,
                        **cursor,
                    },
                )
                if result.isError:
                    raise RuntimeError(
                        "Falló la carga. " + result.content[0].text[:300]
                    )
                cursor = result.structuredContent
        return cursor["video"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Subir un video al estudio por MCP")
    parser.add_argument("archivo", type=Path)
    args = parser.parse_args()
    if not os.getenv("PX_MCP_KEY"):
        parser.error("Configura PX_MCP_KEY en el entorno del cliente.")
    url = os.getenv("PX_MCP_URL") or LOCAL
    if not url.startswith(("https://", "http://127.0.0.1", "http://localhost")):
        parser.error("PX_MCP_URL debe usar https.")
    print(asyncio.run(upload(args.archivo, os.environ["PX_MCP_KEY"], url)))
