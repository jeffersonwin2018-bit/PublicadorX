"""Local file client. Only this process needs access to the chosen video."""

import argparse
import asyncio
import base64
import os
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


async def upload(path: Path, key: str, url: str = "http://127.0.0.1:8765/mcp/"):
    size = path.stat().st_size
    if not 0 < size <= 250 * 1024**2:
        raise ValueError("Usa un MP4 de hasta 250 MiB.")
    async with (
        httpx.AsyncClient(
            headers={"Authorization": "Bearer " + key}, timeout=60, trust_env=False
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
                        "Falló la carga. Revisa la clave, el tamaño y el formato del video."
                    )
                cursor = result.structuredContent
        return cursor["video"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Subir un reel al estudio local por MCP"
    )
    parser.add_argument("archivo", type=Path)
    args = parser.parse_args()
    if not os.getenv("PX_MCP_KEY"):
        parser.error("Configura PX_MCP_KEY en el entorno del cliente.")
    print(asyncio.run(upload(args.archivo, os.environ["PX_MCP_KEY"])))
