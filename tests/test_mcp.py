"""Asistentes: permisos, límites, autorización remota y compatibilidad con las herramientas originales."""

import asyncio
import base64
import hashlib
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

import subir
from publicadorx import keys, posts, systems, web
from publicadorx.config import settings
from publicadorx.db import db

from .base import PASSWORD, Case, sample

ORIGINAL = {
    "consultar_marca",
    "subir_bloque",
    "ver_fotograma",
    "proponer_texto",
    "publicar_aprobado",
}


class Real(unittest.TestCase):
    """Servidor uvicorn real con un cliente MCP real."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        cls.url = f"http://127.0.0.1:{port}"
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app:app", "--port", str(port), "--no-access-log", "--log-level", "error"],
            env={**os.environ, "PX_DATA": tmp.name, "PX_WORKER": "1"},
            cwd=Path(__file__).parent.parent,
        )
        cls.addClassCleanup(server.wait, 20)
        cls.addClassCleanup(server.terminate)
        cls.web = httpx.Client(base_url=cls.url, headers={"X-PX": "studio"}, timeout=30)
        cls.addClassCleanup(cls.web.close)
        for _ in range(200):
            try:
                cls.web.get("/session").raise_for_status()
                break
            except httpx.ConnectError:
                time.sleep(0.1)
        cls.web.post("/api/login", json={"password": PASSWORD}).raise_for_status()
        cls.web.post("/api/1/demo", json={"network": "Instagram", "label": "Demo"}).raise_for_status()
        body = {"name": "Prueba", "scopes": list(keys.SCOPES)}
        cls.key = cls.web.post("/api/1/keys", json=body).json()["key"]

    def test_file_client(self):
        vid = asyncio.run(subir.upload(sample(), self.key, self.url + "/mcp/"))
        content = self.web.get("/api/1/videos/" + vid).raise_for_status().content
        self.assertEqual(content, sample().read_bytes())

    def test_flow(self):
        asyncio.run(self.flow())

    async def flow(self):
        async with (
            httpx.AsyncClient(headers={"Authorization": "Bearer " + self.key}) as client,
            streamable_http_client(self.url + "/mcp", http_client=client) as (read, write, _),
            ClientSession(read, write) as agent,
        ):
            await agent.initialize()
            tools = {t.name for t in (await agent.list_tools()).tools}
            self.assertLessEqual(ORIGINAL, tools)
            self.assertFalse([t for t in tools if "aprobar" in t or "vincular" in t])

            async def call(name, **args):
                r = await agent.call_tool(name, args)
                self.assertFalse(r.isError, r.content[0].text[:300] if r.isError else "")
                return r.structuredContent

            async def refused(name, **args):
                self.assertTrue((await agent.call_tool(name, args)).isError, name)

            info = await call("consultar_marca")
            self.assertEqual((info["name"], info["purpose"]), ("Jinfax", "Contenido personal"))
            data, blocks = sample().read_bytes(), {}
            for i, part in enumerate((data[:1024], data[1024:])):
                blocks = await call(
                    "subir_bloque", datos_base64=base64.b64encode(part).decode(), nombre="reel.mp4", ultimo=bool(i), **blocks
                )
            vid = blocks["video"]
            image = await agent.call_tool("ver_fotograma", {"video": vid, "segundo": 0.2})
            self.assertEqual(image.content[0].type, "image")
            text = {"video": vid, "titulo": "Escena", "descripcion": "Versión de prueba"}
            await refused("proponer_texto", **text, cuenta=99)
            p = await call("proponer_texto", **text, cuenta=1)
            self.assertEqual(p["status"], "review")
            await refused("publicar_aprobado", publicacion=p["id"], revision=1)
            approve = lambda r: self.web.post(
                "/api/1/approval", json={"post": p["id"], "revision": r, "approve": True}
            ).raise_for_status()
            approve(1)
            self.assertEqual(len((await call("listar_publicaciones", estado="approved"))["publicaciones"]), 1)
            await call("proponer_texto", **{**text, "titulo": "Otra"}, cuenta=1, revision=2)
            for revision in (2, 3):
                await refused("publicar_aprobado", publicacion=p["id"], revision=revision)
            approve(3)
            r = await call("programar_aprobado", publicacion=p["id"], revision=4, fecha="2027-06-01T10:00")
            self.assertEqual(r["status"], "scheduled")
            self.assertEqual(len((await call("consultar_calendario"))["programadas"]), 1)
            await call("cancelar_programacion", publicacion=p["id"])
            self.assertEqual((await call("publicar_aprobado", publicacion=p["id"], revision=4))["status"], "simulated")
            self.assertEqual((await call("consultar_estado", publicacion=p["id"]))["status"], "simulated")


class Rules(Case):
    def setUp(self):
        super().setUp()
        # El gestor de sesiones MCP arranca una sola vez por proceso: todo comparte este arranque.
        self.web = self.enterContext(
            TestClient(web.app, base_url="http://127.0.0.1:8765", headers={"X-PX": "studio"})
        )

    def test_rules(self):
        self.web.post("/api/login", json={"password": PASSWORD}).raise_for_status()
        for check in (self.scopes, self.isolation, self.agent_work, self.throttle, self.remote):
            with self.subTest(check.__name__):
                check()

    def call(self, key, tool, base="", **args):
        r = self.web.post(
            base + "/mcp",
            headers={"Authorization": "Bearer " + key, "Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}},
        )
        if r.status_code != 200:
            return r.status_code, None
        line = next(x for x in r.text.splitlines() if x.startswith("data:"))
        result = json.loads(line[5:])["result"]
        return result.get("isError", False), result.get("structuredContent") or result["content"][0].get("text")

    def key(self, *scopes, brand=1):
        return self.web.post(f"/api/{brand}/keys", json={"name": "Clave", "scopes": list(scopes)}).json()["key"]

    def scopes(self):
        key = self.key("leer")
        self.assertFalse(self.call(key, "consultar_marca")[0])
        for tool, args in (
            ("proponer_texto", {"video": "x", "cuenta": 1, "titulo": "a", "descripcion": "b"}),
            ("publicar_aprobado", {"publicacion": 1, "revision": 1}),
            ("programar_aprobado", {"publicacion": 1, "revision": 1, "fecha": "2027-01-01"}),
            ("analizar_video", {"video": "x"}),
            ("consultar_metricas", {}),
        ):
            error, message = self.call(key, tool, **args)
            self.assertTrue(error, tool)
            self.assertIn("permiso", message)
        denied = [a for a in self.web.get("/api/1/audit").json() if a["action"] == "mcp.denegado"]
        self.assertEqual(len(denied), 5)
        with db() as c:
            stored = c.execute("SELECT group_concat(digest) FROM mcp_keys").fetchone()[0]
        self.assertNotIn(key, stored)
        # Una clave MCP no abre la API del propietario y la sesión no abre el MCP.
        outside = TestClient(web.app)
        r = outside.get("/api/brands", headers={"Authorization": "Bearer " + key})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(self.web.get("/mcp/").status_code, 401)
        self.assertEqual(self.web.post("/api/1/keys", json={"name": "x", "scopes": ["aprobar"]}).status_code, 422)
        listed = self.web.get("/api/1/keys").json()
        self.web.delete(f"/api/1/keys/{listed[0]['id']}").raise_for_status()
        self.assertEqual(self.call(key, "consultar_marca")[0], 401)

    def isolation(self):
        vid, mine = self.video(1), self.key(*keys.SCOPES, brand=2)
        error, info = self.call(mine, "consultar_marca")
        self.assertEqual((info["name"], info["videos"]), ("Xapiensys", []))
        for tool in ("ver_fotograma", "consultar_analisis"):
            args = {"video": vid} | ({"segundo": 0} if tool == "ver_fotograma" else {})
            self.assertTrue(self.call(mine, tool, **args)[0])
        self.account("Instagram", "300", 2)
        text = json.dumps(self.call(mine, "consultar_marca")[1])
        self.assertNotIn("secreto", text)

    def agent_work(self):
        key, vid, acc = self.key(*keys.SCOPES), self.video(1), self.account("Instagram", "500")
        self.assertIn("no tiene proveedor", self.call(key, "generar_propuestas", video=vid)[1])
        info = self.call(key, "consultar_analisis", video=vid)[1]
        self.assertTrue(info["momentos_sugeridos"])
        good = {k: "" for k in ("tema", "resumen", "mensaje_principal", "publico", "tipo_contenido", "tono", "contexto_visual")}
        good |= {k: [] for k in ("productos_servicios", "palabras_clave", "hechos_verificables", "momentos", "mejoras")}
        good["gancho"] = {"texto": "", "tipo": "visual", "evaluacion": ""}
        self.assertTrue(self.call(key, "guardar_analisis", video=vid, analisis={"tema": "x"})[0])
        self.assertFalse(self.call(key, "guardar_analisis", video=vid, analisis=good)[0])
        self.assertFalse(self.call(key, "guardar_transcripcion", video=vid, segmentos=[{"start": 0, "end": 2, "text": "Hola a todos"}])[0])
        r = self.call(key, "guardar_propuestas", video=vid, propuestas={"Instagram": [{"titulo": "Ahorra 90 %", "descripcion": "Garantizado", "hashtags": ["ia"]}]})[1]
        self.assertEqual(len(r["proposals"]["Instagram"][0]["warnings"]), 2)
        p = next(p for p in posts.listing(1) if p["account"] == acc)
        self.assertEqual((p["status"], p["author"]), ("review", "mcp:Clave"))
        # El propietario fija la fecha: un asistente no la adelanta, cambia ni cancela.
        posts.approval(1, p["id"], 1, True)
        posts.schedule(1, p["id"], 2, "2027-05-01T10:00")
        for tool, args in (
            ("publicar_aprobado", {"revision": 2}),
            ("programar_aprobado", {"revision": 2, "fecha": "2027-04-01T10:00"}),
            ("cancelar_programacion", {}),
        ):
            self.assertTrue(self.call(key, tool, publicacion=p["id"], **args)[0], tool)
        self.assertEqual(self.post(p["id"])["status"], "scheduled")

    def throttle(self):
        codes = {self.call("mala", "consultar_marca")[0] for _ in range(35)}
        self.assertEqual(codes, {401, 429})
        web.denied.hits.clear()

    def remote(self):
        self.assertEqual(self.web.get("/.well-known/oauth-protected-resource").status_code, 404)
        self.enterContext(patch.object(settings, "public_url", "https://testserver"))
        base = "https://testserver"
        r = self.web.post(base + "/mcp", json={})
        self.assertEqual(r.status_code, 401)
        self.assertIn("/.well-known/oauth-protected-resource/mcp", r.headers["www-authenticate"])
        meta = self.web.get(base + "/.well-known/oauth-protected-resource/mcp").json()
        self.assertEqual(meta["resource"], base + "/mcp")
        server = self.web.get(base + "/.well-known/oauth-authorization-server").json()
        back = "https://chatgpt.com/connector_platform_oauth_redirect"
        outside = TestClient(web.app, base_url=base)  # Sin cabecera del estudio ni sesión.
        bad = outside.post("/register", json={"redirect_uris": ["https://malo.com/cb"]})
        self.assertEqual(bad.status_code, 400)
        cid = outside.post(server["registration_endpoint"], json={"client_name": "ChatGPT", "redirect_uris": [back]}).json()["client_id"]
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        query = {
            "client_id": cid, "redirect_uri": back, "response_type": "code", "state": "s1",
            "code_challenge": challenge, "code_challenge_method": "S256", "resource": base + "/mcp",
        }
        start = lambda **kw: outside.get("/authorize", params={**query, **kw}, follow_redirects=False)
        self.assertEqual(start(redirect_uri="https://chatgpt.com/otra").status_code, 400)
        self.assertIn("error=invalid_request", start(code_challenge_method="plain").headers["location"])
        ticket = start().headers["location"].split("/")[-1]
        self.assertEqual(outside.get("/api/oauth/" + ticket).status_code, 401)
        owner = TestClient(web.app, base_url=base, headers={"X-PX": "studio"})
        owner.post("/api/login", json={"password": PASSWORD}).raise_for_status()
        self.assertEqual(owner.get("/api/oauth/" + ticket).json()["name"], "ChatGPT")
        body = {"allow": True, "brand": 2, "scopes": ["leer", "proponer"]}
        to = owner.post("/api/oauth/" + ticket, json=body).json()["redirect"]
        params = {k: v[0] for k, v in parse_qs(urlsplit(to).query).items()}
        self.assertEqual((params["state"], params["iss"]), ("s1", base))
        form = {"grant_type": "authorization_code", "client_id": cid, "code": params["code"], "redirect_uri": back}
        # Un verificador incorrecto consume el código: no hay segunda oportunidad.
        self.assertEqual(outside.post("/token", data={**form, "code_verifier": "x" * 50}).status_code, 400)
        self.assertEqual(outside.post("/token", data={**form, "code_verifier": verifier}).status_code, 400)
        ticket = start().headers["location"].split("/")[-1]
        to = owner.post("/api/oauth/" + ticket, json=body).json()["redirect"]
        form["code"] = parse_qs(urlsplit(to).query)["code"][0]
        tokens = outside.post("/token", data={**form, "code_verifier": verifier}).json()
        error, info = self.call(tokens["access_token"], "consultar_marca", base)
        self.assertEqual(info["name"], "Xapiensys")
        self.assertTrue(self.call(tokens["access_token"], "publicar_aprobado", base, publicacion=1, revision=1)[0])
        renew = {"grant_type": "refresh_token", "client_id": cid, "refresh_token": tokens["refresh_token"]}
        fresh = outside.post("/token", data=renew).json()
        self.assertEqual(outside.post("/token", data=renew).status_code, 400)
        self.assertEqual(self.call(tokens["access_token"], "consultar_marca", base)[0], 401)
        self.assertFalse(self.call(fresh["access_token"], "consultar_marca", base)[0])
        granted = next(k for k in keys.listing(2) if k["kind"] == "oauth")
        keys.revoke(2, granted["id"])
        self.assertEqual(self.call(fresh["access_token"], "consultar_marca", base)[0], 401)
        renew["refresh_token"] = fresh["refresh_token"]
        self.assertEqual(outside.post("/token", data=renew).status_code, 400)
        denied = start().headers["location"].split("/")[-1]
        to = owner.post("/api/oauth/" + denied, json={"allow": False}).json()["redirect"]
        self.assertIn("error=access_denied", to)


class Archive(Case):
    def test_archived_system_revokes_keys(self):
        key = keys.create(1, "Clave", ["leer"])["key"]
        self.assertTrue(keys.authenticate("Bearer " + key))
        systems.archive(1, True)
        self.assertIsNone(keys.authenticate("Bearer " + key))
        systems.archive(1, False)
        self.assertIsNone(keys.authenticate("Bearer " + key))
