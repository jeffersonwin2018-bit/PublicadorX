"""Utilidades comunes. Las respuestas de las redes son simuladas: ninguna prueba sale a Internet."""

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["PX_WORKER"] = "0"  # Las pruebas ejecutan la cola de forma explícita.
for name in ("PX_DATA", "PX_PUBLIC_URL", "PX_SETUP_TOKEN", "PX_PORT"):
    os.environ.pop(name, None)

import httpx
from fastapi.testclient import TestClient

from publicadorx import authserver, db as database, jobs, media, security, systems, web
from publicadorx.config import settings
from publicadorx.connectors.base import Option

PASSWORD = "una clave de prueba"
_dir = tempfile.TemporaryDirectory()
SAMPLE = Path(_dir.name) / "reel.mp4"


def sample():
    """Tres escenas de color, 4 segundos, vertical, con audio."""
    if not SAMPLE.exists():
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                "color=red:s=180x320:r=10:d=1.5[a];color=blue:s=180x320:r=10:d=1.5[b];color=white:s=180x320:r=10:d=1[c];[a][b][c]concat=n=3",
                "-f", "lavfi", "-i", "sine=440:d=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", SAMPLE,
            ],
            check=True,
        )
    return SAMPLE


class Provider:
    """Sustituye httpx.request. Cada ruta es (método, fragmento de URL, respuesta o función)."""

    def __init__(self, *routes):
        self.routes, self.calls = list(routes), []

    def __call__(self, method, url, **kw):
        if hasattr(kw.get("content"), "read"):
            kw["content"] = kw["content"].read()
        self.calls.append((method, url, kw))
        for i, (m, part, answer) in enumerate(self.routes):
            if m == method and part in url:
                if isinstance(answer, list):
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                if callable(answer):
                    answer = answer(url, kw)
                if isinstance(answer, Exception):
                    raise answer
                status, data, headers = 200, answer, {}
                if isinstance(answer, tuple):
                    status, data, headers = (*answer, {})[:3]
                return httpx.Response(
                    status, json=data, headers=headers, request=httpx.Request(method, url)
                )
        raise AssertionError(f"Petición inesperada: {method} {url}")

    def count(self, method, part):
        return sum(1 for m, u, _ in self.calls if m == method and part in u)

    def sent(self, part):
        return next(kw for m, u, kw in self.calls if part in u and m in ("POST", "PUT"))


class Case(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(settings, "root", Path(tmp)))
        self.enterContext(patch.object(systems, "save_avatar"))
        self.enterContext(patch("time.sleep"))
        security.logins.hits.clear()
        web.denied.hits.clear()
        authserver.waiting.clear()
        web.pending.clear(), web.choices.clear()
        database.init()

    def client(self, login=True):
        c = TestClient(
            web.app, base_url="http://127.0.0.1:8765", headers={"X-PX": "studio"}
        )
        if login:
            c.post("/api/login", json={"password": PASSWORD}).raise_for_status()
        return c

    def provider(self, *routes):
        fake = Provider(*routes)
        self.enterContext(patch.object(httpx, "request", fake))
        return fake

    def video(self, brand=1):
        with sample().open("rb") as f:
            return media.ingest(brand, "reel.mp4", f)

    def account(self, network, remote="77", brand=1, provider=None, client=None, scopes=(), token=None):
        provider = provider or {"Facebook": "meta", "Instagram": "meta"}.get(
            network, network.lower()
        )
        if not systems.client_of(brand, provider):
            systems.set_client(
                brand,
                provider,
                client
                or (
                    {"client_id": "a.apps.googleusercontent.com", "client_secret": "s"}
                    if provider == "youtube"
                    else {"key": "123", "secret": "s"}
                ),
            )
        token = token or {
            "access": "acceso-secreto",
            "refresh": "refresco-secreto",
            "expires": time.time() + 86400,
        }
        systems.link(
            brand,
            provider,
            [Option(network, "Cuenta " + network, remote, token, scopes=list(scopes))],
            systems.client_of(brand, provider),
        )
        return next(
            a["id"]
            for a in systems.accounts(brand)
            if a["network"] == network and a["remote"] == remote
        )

    def post(self, post):
        with database.db() as c:
            return jobs.load_post(c, post)

    def advance(self, times=1):
        """Adelanta el reloj de la cola y ejecuta lo pendiente."""
        for _ in range(times):
            with database.db(write=True) as c:
                c.execute("UPDATE jobs SET run_at=0 WHERE state='queued' AND kind NOT IN ('daily','metrics')")
            jobs.drain(1)
