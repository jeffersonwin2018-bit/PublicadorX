import asyncio
import base64
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

import subir
import youtube


class Studio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.video = Path(tmp.name) / "reel.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=180x320:rate=10",
                "-t",
                "1",
                "-c:v",
                "libx264",
                cls.video,
            ],
            check=True,
        )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        cls.url = f"http://127.0.0.1:{port}"
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app:app",
                "--port",
                str(port),
                "--no-access-log",
                "--log-level",
                "error",
            ],
            env={**os.environ, "PX_DATA": tmp.name},
        )
        cls.addClassCleanup(server.wait, 10)
        cls.addClassCleanup(server.terminate)
        cls.web = httpx.Client(base_url=cls.url, headers={"X-PX": "studio"})
        cls.addClassCleanup(cls.web.close)
        for _ in range(100):
            try:
                cls.web.get("/session").raise_for_status()
                break
            except httpx.ConnectError:
                time.sleep(0.1)
        cls.web.post(
            "/api/login", json={"password": secrets.token_hex(20)}
        ).raise_for_status()
        for b in (1, 2):
            cls.web.post(
                f"/api/{b}/demo", json={"network": "Instagram", "label": "Demo"}
            ).raise_for_status()

    def post(self, endpoint, **kw):
        return self.web.post("/api/1/" + endpoint, json=kw).raise_for_status().json()

    def test_systems(self):
        brands = self.web.get("/api/brands").json()["brands"]
        self.assertEqual(
            [(b["name"], b["purpose"]) for b in brands[:2]],
            [("Jinfax", "Contenido personal"), ("Xapiensys", "Ventas")],
        )
        more = (
            self.web.post("/api/brands", json={"name": "Otro", "purpose": "Educación"})
            .raise_for_status()
            .json()
        )
        info = self.web.get(f"/api/{more}/state").raise_for_status().json()
        self.assertEqual(info["purpose"], "Educación")
        self.assertEqual(info["accounts"], [])
        self.assertEqual(
            self.web.post("/api/brands", json={"name": "Otro"}).status_code, 409
        )

    def test_google_setup(self):
        endpoint = "/api/1/google-client"
        self.assertEqual(
            self.web.post(endpoint, files={"file": ("bad.json", b"{}")}).status_code,
            422,
        )
        secret = secrets.token_urlsafe(32)
        payload = json.dumps(
            {
                "installed": {
                    "client_id": "test.apps.googleusercontent.com",
                    "client_secret": secret,
                }
            }
        )
        files = {"file": ("installed.json", payload)}
        self.assertEqual(
            httpx.post(
                self.url + endpoint, headers={"X-PX": "studio"}, files=files
            ).status_code,
            401,
        )
        self.web.post(endpoint, files=files).raise_for_status()
        brands = self.web.get("/api/brands").json()["brands"]
        self.assertEqual([b["youtube"] for b in brands[:2]], [1, 0])
        self.assertNotIn(secret, json.dumps(brands))
        self.assertNotIn(secret, self.web.get("/api/1/state").text)
        headers = {"host": "127.0.0.1:8765"}
        self.assertEqual(
            self.web.post("/api/2/youtube", headers=headers).status_code, 422
        )
        url = self.web.post("/api/1/youtube", headers=headers).raise_for_status().json()
        self.assertTrue(url.startswith("https://accounts.google.com/"))
        self.assertNotIn(secret, url)
        self.assertIn("code_challenge_method=S256", url)
        self.assertEqual(
            self.web.get("/oauth/callback?state=wrong&code=unused").status_code, 400
        )

    def test_auth(self):
        key = self.post("key", revoke=False)
        self.assertEqual(
            httpx.get(
                self.url + "/api/brands", headers={"Authorization": "Bearer " + key}
            ).status_code,
            401,
        )
        self.assertEqual(self.web.get("/mcp/").status_code, 401)
        self.post("key", revoke=True)
        self.assertEqual(
            httpx.get(
                self.url + "/mcp/", headers={"Authorization": "Bearer " + key}
            ).status_code,
            401,
        )

    def test_upload_and_race(self):
        upload = "/api/1/videos"
        self.assertEqual(
            self.web.post(upload, files={"file": ("bad.mp4", b"invalid")}).status_code,
            422,
        )
        video = (
            self.web.post(upload, files={"file": ("ok.mp4", self.video.read_bytes())})
            .raise_for_status()
            .json()
        )
        self.assertEqual(self.web.get("/api/2/videos/" + video).status_code, 404)
        p = self.post(
            "draft",
            video=video,
            account=1,
            title="Hola",
            description="Prueba",
            revision=0,
        )
        self.post("approval", post=p["id"], revision=1, approve=True)
        with ThreadPoolExecutor(2) as pool:
            codes = list(
                pool.map(
                    lambda _: (
                        self.web.post(
                            "/api/1/publish", json={"post": p["id"], "revision": 2}
                        ).status_code
                    ),
                    range(2),
                )
            )
        self.assertEqual(sorted(codes), [200, 409])

    def test_file_client(self):
        key = self.post("key", revoke=False)
        vid = asyncio.run(subir.upload(self.video, key, self.url + "/mcp/"))
        response = self.web.get("/api/1/videos/" + vid).raise_for_status()
        self.assertEqual(response.content, self.video.read_bytes())

    def test_mcp(self):
        asyncio.run(self.mcp_flow())

    async def mcp_flow(self):
        key = self.post("key", revoke=False)
        async with (
            httpx.AsyncClient(headers={"Authorization": "Bearer " + key}) as client,
            streamable_http_client(self.url + "/mcp/", http_client=client) as (
                read,
                write,
                _,
            ),
            ClientSession(read, write) as agent,
        ):
            await agent.initialize()
            tools = await agent.list_tools()
            self.assertEqual(
                {t.name for t in tools.tools},
                {
                    "consultar_marca",
                    "subir_bloque",
                    "ver_fotograma",
                    "proponer_texto",
                    "publicar_aprobado",
                },
            )

            async def call(name, **args):
                result = await agent.call_tool(name, args)
                self.assertFalse(
                    result.isError,
                    result.content[0].text[:200] if result.isError else "",
                )
                return result.structuredContent

            info = await call("consultar_marca")
            self.assertEqual([a["id"] for a in info["accounts"]], [1])
            self.assertEqual(info["name"], "Jinfax")
            self.assertEqual(info["purpose"], "Contenido personal")
            data = self.video.read_bytes()
            blocks = {}
            for i, part in enumerate((data[:1024], data[1024:])):
                blocks = await call(
                    "subir_bloque",
                    datos_base64=base64.b64encode(part).decode(),
                    nombre="reel.mp4",
                    ultimo=bool(i),
                    **blocks,
                )
            vid = blocks["video"]
            frame = await agent.call_tool(
                "ver_fotograma", {"video": vid, "segundo": 0.2}
            )
            self.assertEqual(frame.content[0].type, "image")
            draft = {
                "video": vid,
                "titulo": "Escena",
                "descripcion": "Versión de prueba",
                "cuenta": 2,
            }
            self.assertTrue((await agent.call_tool("proponer_texto", draft)).isError)
            draft["cuenta"] = 1
            p = await call("proponer_texto", **draft)
            send = {"publicacion": p["id"], "revision": 1}
            self.assertTrue((await agent.call_tool("publicar_aprobado", send)).isError)
            self.post("approval", post=p["id"], revision=1, approve=True)
            draft["titulo"] = "Otra escena"
            await call("proponer_texto", **draft, revision=2)
            for revision in (2, 3):
                send["revision"] = revision
                self.assertTrue(
                    (await agent.call_tool("publicar_aprobado", send)).isError
                )
            self.post("approval", post=p["id"], revision=3, approve=True)
            sent = await call("publicar_aprobado", publicacion=p["id"], revision=4)
            self.assertEqual(sent["status"], "simulated")

    def test_youtube_mock(self):
        with (
            patch.object(
                youtube, "token", return_value={"access_token": secrets.token_hex()}
            ),
            patch.object(youtube, "channel", return_value=("channel", "Demo")),
            patch.object(httpx, "post") as post,
            patch.object(httpx, "put") as put,
        ):
            with self.assertRaises(ValueError):
                youtube.upload("", "wrong", self.video, "Título", "Cuerpo")
            post.assert_not_called()
            post.return_value.raise_for_status.return_value.headers = {
                "location": "https://www.googleapis.com/session"
            }
            put.return_value.raise_for_status.return_value.json.return_value = {
                "id": "123",
                "status": {"privacyStatus": "private"},
            }
            result = youtube.upload("", "channel", self.video, "Título", "Cuerpo")
            self.assertEqual(result, "123 · private")
            self.assertEqual(
                post.call_args.kwargs["json"]["snippet"]["title"], "Título"
            )
            put.assert_called_once()
