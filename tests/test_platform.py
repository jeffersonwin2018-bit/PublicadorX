"""Migración, sesiones, copias, biblioteca y preparación de video."""

import json
import secrets
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from publicadorx import __main__ as cli
from publicadorx import analysis, backup, db as database, jobs, keys, media, posts, security, systems, web
from publicadorx.config import Settings, settings

from .base import PASSWORD, Case, sample

ORIGINAL = """
CREATE TABLE owner(id INTEGER PRIMARY KEY, salt BLOB, password BLOB);
CREATE TABLE brands(id INTEGER PRIMARY KEY, name TEXT UNIQUE, digest TEXT UNIQUE, purpose TEXT NOT NULL DEFAULT '', networks TEXT, priority INTEGER NOT NULL DEFAULT 0);
CREATE TABLE google_clients(brand INTEGER PRIMARY KEY, config BLOB NOT NULL);
CREATE TABLE social_clients(brand INTEGER, provider TEXT, config BLOB NOT NULL, PRIMARY KEY(brand,provider));
CREATE TABLE accounts(id INTEGER PRIMARY KEY, brand INTEGER, network TEXT, label TEXT, remote TEXT, token BLOB, UNIQUE(brand,network,remote));
CREATE TABLE videos(id TEXT PRIMARY KEY, brand INTEGER, name TEXT, duration REAL, width INTEGER, height INTEGER);
CREATE TABLE posts(id INTEGER PRIMARY KEY, brand INTEGER, video TEXT, account INTEGER, title TEXT, description TEXT, status TEXT, revision INTEGER, result TEXT DEFAULT '', UNIQUE(video,account));
INSERT INTO brands(id,name,purpose) VALUES(1,'Jinfax','Contenido personal'),(2,'Xapiensys','Ventas'),(3,'Otro','Mío');
"""


class Migration(Case):
    def test_original_installation(self):
        """Una base de la primera versión conserva clientes, cuentas, clave MCP y contraseña."""
        with tempfile.TemporaryDirectory() as tmp, patch.object(settings, "root", Path(tmp)):
            root = Path(tmp)
            key = Fernet.generate_key()
            (root / "master.key").write_bytes(key)
            box = Fernet(key)
            google = {"client_id": "a.apps.googleusercontent.com", "client_secret": "s"}
            c = sqlite3.connect(root / "studio.sqlite")
            c.executescript(ORIGINAL)
            salt = secrets.token_bytes(16)
            c.execute("INSERT INTO owner VALUES(1,?,?)", (salt, security._derive(PASSWORD, salt)))
            for b in (1, 2):
                c.execute("INSERT INTO google_clients VALUES(?,?)", (b, box.encrypt(json.dumps(google).encode())))
            c.execute("UPDATE brands SET digest=? WHERE id=2", (security.digest("clave-vieja"),))
            c.execute("INSERT INTO accounts VALUES(1,2,'Instagram','@x','5',?)", (box.encrypt(b"token-viejo"),))
            c.execute("INSERT INTO accounts VALUES(2,2,'YouTube','Canal','6',?)", (box.encrypt(b"1//refresh"),))
            c.execute("INSERT INTO videos VALUES('v1',2,'Video',4,180,320)")
            shutil.copy(sample(), root / "v1.mp4")
            c.execute("INSERT INTO posts VALUES(1,2,'v1',1,'Hola','','approved',2,'')")
            c.commit(), c.close()
            database.init()
            database.init()  # Repetible.
            self.assertEqual((root / "master.key").read_bytes(), key)
            self.assertEqual(len(backup.listing()), 1)
            self.assertEqual(systems.client_of(1, "youtube"), google)
            self.assertEqual([b["name"] for b in systems.listing()], ["Xapiensys", "Jinfax", "Otro"])
            self.assertEqual(systems.context(2, 1)[1].token, {"access": "token-viejo"})
            self.assertEqual(systems.context(2, 2)[1].token, {"refresh": "1//refresh"})
            self.assertEqual(keys.authenticate("Bearer clave-vieja")["brand"], 2)
            # La aprobación antigua no fijaba archivo ni opciones: hay que revisarla otra vez.
            self.assertEqual(posts.listing(2)[0]["status"], "review")
            self.assertEqual(media.path_of(2, "v1").read_bytes(), sample().read_bytes())
            posts.approval(2, 1, 2, True)
            security.login(PASSWORD, "x")

    def test_missing_master_key_stops(self):
        (settings.root / "master.key").unlink()
        with self.assertRaises(RuntimeError):
            database.init()
        self.assertFalse((settings.root / "master.key").exists())

    def test_backup_and_restore(self):
        systems.create("Antes")
        copy = backup.snapshot("manual")
        systems.create("Después")
        cli.main(["restaurar", str(copy)])
        names = [b["name"] for b in systems.listing()]
        self.assertIn("Antes", names)
        self.assertNotIn("Después", names)
        self.assertTrue(any("antes-de-restaurar" in b["name"] for b in backup.listing()))


class Access(Case):
    def test_everything_requires_the_owner(self):
        out = self.client(login=False)
        open_paths = {"/", "/session", "/health", "/api/login", "/register", "/token", "/authorize"}
        for route in web.app.routes:
            for method in getattr(route, "methods", None) or ():
                path = route.path
                if method == "HEAD" or path in open_paths or path.startswith(("/media/", "/.well-known")):
                    continue
                for name in ("brand", "video", "account", "post", "job", "key", "provider", "ticket", "name"):
                    path = path.replace("{" + name + "}", "1")
                with self.subTest(f"{method} {path}"):
                    self.assertEqual(out.request(method, path).status_code, 401)

    def test_csrf_and_headers(self):
        web_client = self.client()
        r = web_client.post("/api/brands", json={"name": "X"}, headers={"X-PX": ""})
        self.assertEqual(r.status_code, 403)
        r = web_client.post("/api/brands", json={"name": "X"}, headers={"Origin": "https://malo.com"})
        self.assertEqual(r.status_code, 403)
        r = web_client.get("/")
        self.assertIn("frame-ancestors 'none'", r.headers["content-security-policy"])
        self.assertEqual(web_client.get("/", headers={"host": "malo.com"}).status_code, 400)

    def test_login_limits_and_persistence(self):
        good = self.client()
        self.assertTrue(good.get("/session").json()["logged"])
        out = self.client(login=False)
        codes = [out.post("/api/login", json={"password": "otra clave larga"}).status_code for _ in range(10)]
        self.assertEqual((codes[0], codes[-1]), (401, 429))
        security.logins.hits.clear()
        cookie = good.cookies["px"]
        self.assertTrue(security.logged(cookie))  # Vive en la base: sobrevive a un reinicio.
        with database.db() as c:
            self.assertNotIn(cookie, str([tuple(r) for r in c.execute("SELECT * FROM sessions")]))
        r = good.post("/api/password", json={"current": PASSWORD, "new": "clave nueva larga"})
        self.assertEqual(r.status_code, 200)
        good.post("/api/logout").raise_for_status()
        self.assertFalse(security.logged(cookie))
        self.assertEqual(out.post("/api/login", json={"password": PASSWORD}).status_code, 401)

    def test_public_server_needs_setup_code(self):
        out = TestClient(web.app, base_url="https://testserver", headers={"X-PX": "studio"})
        with patch.object(settings, "public_url", "https://testserver"):
            body = {"password": PASSWORD}
            self.assertEqual(out.post("/api/login", json=body).status_code, 403)
            with patch.object(settings, "setup_token", "codigo"):
                self.assertEqual(out.post("/api/login", json=body).status_code, 403)
                r = out.post("/api/login", json={**body, "setup": "codigo"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("Secure", r.headers["set-cookie"])

    def test_configuration(self):
        for bad in ("http://x.com", "https://x.com/ruta", "x.com"):
            with self.assertRaises(ValueError):
                Settings({"PX_PUBLIC_URL": bad})
        s = Settings({"PX_PUBLIC_URL": "https://x.com/"})
        self.assertEqual(s.redirect("youtube_agent"), "https://x.com/oauth/callback")
        self.assertEqual(s.redirect("meta"), "https://x.com/oauth/meta")

    def test_signed_media(self):
        vid = self.video()
        out = self.client(login=False)
        with patch.object(settings, "public_url", "https://testserver"):
            path = jobs.public_media(1, vid).removeprefix("https://testserver")
        self.assertEqual(out.get(path).content, sample().read_bytes())
        self.assertEqual(out.get(path.replace("/media/1/", "/media/2/")).status_code, 404)
        parts = path.split("/")
        parts[4] = str(int(time.time()) + 99999)
        self.assertEqual(out.get("/".join(parts)).status_code, 404)

    def test_health(self):
        self.assertEqual(self.client(login=False).get("/health").status_code, 200)

    def test_system_settings(self):
        w = self.client()
        profile = {"tone": "Cercano", "banned": ["barato"], "timezone": "America/Lima", "color": "#112233"}
        r = w.patch("/api/1", json={"name": "Jinfax", "profile": profile, "automation": {"analyze_on_upload": True}})
        self.assertEqual(r.json()["profile"], profile)
        for bad in ({"timezone": "Marte/Base"}, {"color": "rojo"}):
            self.assertEqual(w.patch("/api/1", json={"profile": bad}).status_code, 422)
        self.assertEqual(w.post("/api/brands", json={"name": "Jinfax"}).status_code, 409)
        self.assertEqual(w.post("/api/brands", json={"name": "Otro"}).status_code, 200)
        self.assertEqual(w.patch("/api/99", json={"name": "x"}).status_code, 404)
        w.post("/api/1/logo", files={"file": ("l.jpg", media.frame(1, self.video(), 0))}).raise_for_status()
        self.assertEqual(w.get("/api/1/logo").status_code, 200)
        self.assertEqual(w.post("/api/1/logo", files={"file": ("l.svg", b"<svg/>")}).status_code, 422)


class Library(Case):
    def test_recipes_keep_the_original(self):
        vid = self.video()
        analysis.save_transcript(1, vid, [{"start": 0, "end": 3, "text": "Hola: esto es, una 'prueba' de subtítulos"}], "p")
        sizes = {"vertical_blur": (1080, 1920), "vertical_crop": (1080, 1920), "square": (1080, 1080)}
        with patch.dict(media.RECIPES):
            for recipe in media.RECIPES:
                with self.subTest(recipe):
                    job = jobs.enqueue(1, "render", f"{vid}:{recipe}", {"video": vid, "recipe": recipe})
                    self.advance()
                    self.assertEqual(jobs.status(1, job)["state"], "done", jobs.status(1, job)["message"])
                    new = media.library(1)[0]
                    self.assertEqual((new["parent"], new["recipe"]), (vid, recipe))
                    self.assertEqual((new["info"]["vcodec"], new["info"]["acodec"]), ("h264", "aac"))
                    self.assertAlmostEqual(new["duration"], 4, delta=0.2)
                    if recipe in sizes:
                        self.assertEqual((new["width"], new["height"]), sizes[recipe])
        self.assertEqual(media.path_of(1, vid).read_bytes(), sample().read_bytes())
        leftovers = [p.name for p in (settings.root / "media/1").iterdir() if p.suffix != ".mp4"]
        self.assertEqual(leftovers, [])
        self.assertTrue(analysis.transcript(1, media.library(1)[0]["id"]))

    def test_organize_and_delete(self):
        w, vid = self.client(), self.video()
        w.patch(f"/api/1/videos/{vid}", json={"folder": "Campaña", "tags": ["IA", "ia ", "reel"]}).raise_for_status()
        item = w.get("/api/1/state").json()["videos"][0]
        self.assertEqual((item["folder"], item["tags"]), ("Campaña", ["ia", "reel"]))
        self.assertEqual(w.get(f"/api/1/videos/{vid}/thumb").headers["content-type"], "image/jpeg")
        self.assertEqual(w.delete(f"/api/2/videos/{vid}").status_code, 404)
        path = media.path_of(1, vid)
        w.delete(f"/api/1/videos/{vid}").raise_for_status()
        self.assertFalse(path.exists())

    def test_srt(self):
        srt = media.to_srt([{"start": 0, "end": 4, "text": "palabra " * 12}])
        self.assertTrue(srt.startswith("1\n00:00:00,000 --> "))
        self.assertGreater(srt.count("-->"), 1)
