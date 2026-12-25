"""Conectores frente a respuestas simuladas con la forma documentada por cada proveedor."""

import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx

from publicadorx import posts, systems
from publicadorx.connectors import CONNECTORS
from publicadorx.connectors.base import Rejected, checked_upload
from publicadorx.db import db

from .base import Case

GOOGLE = {"client_id": "a.apps.googleusercontent.com", "client_secret": "secreto-google"}
CHANNEL = {"items": [{"id": "canal", "snippet": {"title": "Mi canal"}, "statistics": {"subscriberCount": "12"}}]}


class Linking(Case):
    def link(self, web, provider, brand=2, expect=200):
        url = web.post(f"/api/{brand}/connect/{provider}")
        if url.status_code != 200:
            return url
        params = parse_qs(urlsplit(url.json()).query)
        path = "callback" if provider.startswith("youtube") else provider
        self.callback = f"/oauth/{path}?code=codigo&state={params['state'][0]}"
        r = web.get(self.callback, follow_redirects=False)
        if r.status_code != 307:
            return r
        ticket = r.headers["location"].split("/")[-1]
        return web.post(f"/api/{brand}/selection", json={"ticket": ticket, "index": 0}), ticket, params

    def meta(self, granted=("pages_show_list", "pages_read_engagement", "pages_manage_posts", "instagram_basic", "instagram_content_publish")):
        return self.provider(
            ("GET", "/oauth/access_token", {"access_token": "acceso-secreto"}),
            ("GET", "/me/permissions", {"data": [{"permission": p, "status": "granted"} for p in granted]}),
            (
                "GET",
                "/me/accounts",
                {
                    "data": [
                        {"id": "5", "name": "Sin tareas"},
                        {
                            "id": "77", "name": "Ventas", "access_token": "acceso-secreto",
                            "instagram_business_account": {"id": "78", "username": "ventas"},
                        },
                    ]
                },
            ),
        )

    def test_meta_flow(self):
        web = self.client()
        self.assertEqual(web.post("/api/2/connect/meta").status_code, 422)
        body = {"key": "123", "secret": "secreto-meta", "config_id": "456"}
        web.post("/api/2/social/meta/client", json=body).raise_for_status()
        self.meta()
        done, ticket, params = self.link(web, "meta")
        self.assertEqual(done.status_code, 200)
        self.assertEqual(params["config_id"], ["456"])
        self.assertNotIn("scope", params)
        self.assertEqual(params["redirect_uri"], ["http://localhost:8765/oauth/meta"])
        # Ni el código ni la selección se pueden reutilizar.
        self.assertEqual(web.get(self.callback).status_code, 400)
        again = web.post("/api/2/selection", json={"ticket": ticket, "index": 0})
        self.assertEqual(again.status_code, 404)
        state = web.get("/api/2/state")
        self.assertEqual({a["network"] for a in state.json()["accounts"]}, {"Facebook", "Instagram"})
        self.assertEqual(web.get("/api/1/state").json()["accounts"], [])
        for secret in ("acceso-secreto", "secreto-meta"):
            self.assertNotIn(secret, state.text)
            self.assertNotIn(secret, web.get("/api/brands").text)
        with db() as c:
            self.assertNotIn(b"acceso-secreto", c.execute("SELECT token FROM accounts").fetchone()[0])

    def test_meta_missing_permissions(self):
        web = self.client()
        web.post("/api/2/social/meta/client", json={"key": "123", "secret": "s"}).raise_for_status()
        self.meta(granted=("pages_show_list",))
        r = self.link(web, "meta")
        self.assertEqual(r.status_code, 422)
        self.assertIn("Faltan permisos", r.json()["detail"])

    def test_localhost_callback_is_forwarded(self):
        web = self.client(False)
        r = web.get("http://localhost:8765/oauth/meta?code=a&state=b", follow_redirects=False)
        self.assertEqual(r.headers["location"], "http://127.0.0.1:8765/oauth/meta?code=a&state=b")
        self.assertEqual(r.headers["referrer-policy"], "no-referrer")

    def test_selection_belongs_to_the_session_and_the_client(self):
        web, other = self.client(), self.client()
        web.post("/api/2/social/meta/client", json={"key": "123", "secret": "s", "config_id": "1"}).raise_for_status()
        self.meta()
        url = web.post("/api/2/connect/meta").json()
        state = parse_qs(urlsplit(url).query)["state"][0]
        callback = f"/oauth/meta?code=x&state={state}"
        self.assertEqual(other.get(callback).status_code, 400)
        state = parse_qs(urlsplit(web.post("/api/2/connect/meta").json()).query)["state"][0]
        r = web.get(f"/oauth/meta?code=x&state={state}", follow_redirects=False)
        body = {"ticket": r.headers["location"].split("/")[-1]}
        self.assertEqual(other.post("/api/2/selection", json=body).status_code, 404)
        self.assertEqual(web.post("/api/1/selection", json=body).status_code, 404)
        listed = web.post("/api/2/selection", json=body)
        self.assertNotIn("acceso-secreto", listed.text)
        # La cuenta no queda vinculada hasta que el propietario la confirma.
        self.assertEqual(web.get("/api/2/state").json()["accounts"], [])
        web.post("/api/2/social/meta/client", json={"key": "123", "secret": "s", "config_id": "2"}).raise_for_status()
        self.assertEqual(web.post("/api/2/selection", json={**body, "index": 0}).status_code, 409)

    def test_reuse_copies_only_the_application(self):
        web = self.client()
        self.account("Facebook", "77", 2)
        web.post("/api/1/reuse/meta", json={"source": 2}).raise_for_status()
        self.assertEqual(systems.client_of(1, "meta"), systems.client_of(2, "meta"))
        self.assertEqual(web.get("/api/1/state").json()["accounts"], [])

    def google(self, channel=CHANNEL, **token):
        return self.provider(
            ("POST", "oauth2.googleapis.com/token", {
                "access_token": "acceso-secreto", "refresh_token": "refresco", "expires_in": 3600,
                "scope": "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly",
                **token,
            }),
            ("GET", "/channels", channel),
        )

    def test_youtube_and_agent_clients_stay_separate(self):
        web = self.client()
        files = {"file": ("cliente.json", json.dumps({"installed": GOOGLE}))}
        self.assertEqual(web.post("/api/2/google-client", files={"file": ("x.json", b"{}")}).status_code, 422)
        web.post("/api/2/google-client", files=files).raise_for_status()
        self.assertEqual(web.post("/api/2/google-client?agent=true", files=files).status_code, 422)
        self.google()
        done, _, params = self.link(web, "youtube")
        self.assertEqual(done.status_code, 200)
        self.assertEqual(params["redirect_uri"], ["http://127.0.0.1:8765/oauth/callback"])
        self.assertEqual(params["code_challenge_method"], ["S256"])
        acc = web.get("/api/2/state").json()["accounts"][0]
        vid = self.video(2)
        p = posts.draft(2, vid, acc["id"], "Título", "")["id"]
        posts.approval(2, p, 1, True)
        with self.assertRaises(posts.HTTPException) as e:
            posts.publish(2, p, 2, "mcp:a")
        self.assertEqual(e.exception.status_code, 403)
        agent = {"client_id": "b.apps.googleusercontent.com", "client_secret": "otro"}
        web.post("/api/2/google-keys", json={**agent, "agent": True}).raise_for_status()
        # Un permiso de agente para otro canal no se acepta.
        self.google({"items": [{"id": "ajeno", "snippet": {"title": "Otro"}}]})
        self.assertEqual(self.link(web, "youtube_agent")[0].status_code, 409)
        fake = self.google()
        self.assertEqual(self.link(web, "youtube_agent")[0].status_code, 200)
        self.assertEqual(posts.publish(2, p, 2, "mcp:a")["status"], "queued")
        with db(write=True) as c:
            c.execute("UPDATE accounts SET token=? WHERE id=?", (systems.seal({"access": "de-la-web", "refresh": "r", "expires": time.time() + 9999}), acc["id"]))
        fake.routes += [
            ("POST", "/upload/youtube/v3/videos", (200, {}, {"location": "https://www.googleapis.com/upload/session"})),
            ("PUT", "/upload/session", {"id": "v1", "status": {"privacyStatus": "private"}}),
            ("GET", "/videos", {"items": [{"status": {"uploadStatus": "processed", "privacyStatus": "private"}}]}),
        ]
        self.advance(2)
        row = self.post(p)
        self.assertEqual((row["status"], row["permalink"]), ("sent", "https://youtu.be/v1"))
        self.assertIn("privado", row["result"])
        used = {kw["headers"]["Authorization"] for _, _, kw in fake.calls if "Authorization" in kw.get("headers", {})}
        self.assertNotIn("Bearer de-la-web", used)

    def test_host_must_match(self):
        web = self.client()
        web.post("/api/2/google-keys", json=GOOGLE).raise_for_status()
        r = web.post("/api/2/connect/youtube", headers={"host": "localhost:8765"})
        self.assertEqual(r.status_code, 422)


class Providers(Case):
    def send(self, network, remote="77", title="Hola", options=None, **kw):
        self.vid, self.acc = self.video(), self.account(network, remote, **kw)
        p = posts.draft(1, self.vid, self.acc, title, "Texto", hashtags="#uno", options=options)["id"]
        posts.approval(1, p, 1, True)
        posts.publish(1, p, 2)
        self.advance()
        return p

    def test_facebook_reel(self):
        fake = self.provider(
            ("GET", "/me", {"id": "77", "name": "Página"}),
            ("GET", "/debug_token", {"data": {"is_valid": True}}),
            ("POST", "/77/video_reels", [{"video_id": "v1", "upload_url": "https://rupload.facebook.com/x"}, {"success": True}]),
            ("POST", "rupload.facebook.com", {"success": True}),
            ("GET", "/v1", [
                {"status": {"publishing_phase": {"status": "in_progress"}}},
                {"status": {"publishing_phase": {"status": "complete"}}, "permalink_url": "/reel/v1/"},
            ]),
        )
        p = self.send("Facebook")
        self.assertEqual(self.post(p)["status"], "processing")
        self.advance(2)
        self.assertEqual(self.post(p)["permalink"], "https://www.facebook.com/reel/v1/")
        finish = [kw for m, u, kw in fake.calls if "video_reels" in u][1]["data"]
        self.assertEqual((finish["video_state"], finish["description"]), ("PUBLISHED", "Hola\n\nTexto\n\n#uno"))
        self.assertTrue(all("v27.0" in u for _, u, _ in fake.calls if "graph.facebook.com" in u))

    def test_wrong_page_never_uploads(self):
        fake = self.provider(("GET", "/me", {"id": "otra", "name": "Otra"}))
        p = self.send("Facebook")
        self.assertEqual(self.post(p)["status"], "failed")
        self.assertEqual(fake.count("POST", ""), 0)

    def tiktok(self, status, **extra):
        return self.provider(
            ("POST", "/video/init/", {"data": {"publish_id": "p1", "upload_url": "https://open-upload.tiktokapis.com/video"}, "error": {"code": "ok"}}),
            ("PUT", "open-upload.tiktokapis.com", (201, {})),
            ("POST", "/status/fetch/", {"data": {"status": status, **extra}, "error": {"code": "ok"}}),
            ("POST", "/creator_info/query/", {"data": {"privacy_level_options": ["SELF_ONLY"], "max_video_post_duration_sec": 60}, "error": {"code": "ok"}}),
        )

    def test_tiktok_inbox_is_not_a_publication(self):
        fake = self.tiktok("SEND_TO_USER_INBOX")
        p = self.send("TikTok")
        self.assertEqual(fake.count("POST", "/inbox/"), 1)
        self.advance()
        row = self.post(p)
        self.assertEqual(row["status"], "inbox")
        self.assertIn("publícalo tú", row["result"])
        # Más tarde el propietario la termina en la app y se detecta.
        fake.routes.insert(0, ("POST", "/status/fetch/", {"data": {"status": "PUBLISH_COMPLETE", "publicaly_available_post_id": [555]}, "error": {"code": "ok"}}))
        self.advance()
        self.assertEqual((self.post(p)["status"], self.post(p)["provider_id"]), ("sent", "555"))

    def test_tiktok_direct_checks_creator_options(self):
        scopes = ["user.info.basic", "video.upload", "video.publish"]
        fake = self.tiktok("PUBLISH_COMPLETE")
        p = self.send("TikTok", options={"mode": "direct", "privacy": "PUBLIC_TO_EVERYONE"}, scopes=scopes)
        self.assertEqual(self.post(p)["status"], "failed")
        self.assertEqual(fake.count("POST", "/video/init/"), 0)
        r = posts.draft(1, self.vid, self.acc, "Hola", "", 2, options={"mode": "direct", "privacy": "SELF_ONLY"})
        posts.approval(1, p, r["revision"], True)
        posts.publish(1, p, r["revision"] + 1)
        self.advance(2)
        self.assertEqual(self.post(p)["status"], "sent")
        self.assertEqual(fake.sent("/video/init/")["json"]["post_info"]["privacy_level"], "SELF_ONLY")

    def test_tiktok_chunks(self):
        fake = self.tiktok("PROCESSING_UPLOAD")
        connector = CONNECTORS["tiktok"]
        path = systems.settings.root / "grande.mp4"
        size = 21 * 1024**2
        with path.open("wb") as f:
            f.truncate(size)
        self.account("TikTok")
        _, ctx = systems.context(1, 1, path=path)
        connector.publish(ctx)
        ranges = [kw["headers"]["Content-Range"] for m, _, kw in fake.calls if m == "PUT"]
        half = 10 * 1024**2
        self.assertEqual(ranges, [f"bytes 0-{half - 1}/{size}", f"bytes {half}-{size - 1}/{size}"])

    def test_tiktok_refresh_must_match_identity(self):
        old = {"refresh": "viejo", "access": "a", "expires": 0}
        acc = self.account("TikTok", "101", token=old)
        saved = lambda: systems.context(1, acc)[1].token
        user = lambda i: {"data": {"user": {"open_id": i, "display_name": "Yo"}}, "error": {"code": "ok"}}
        fake = self.provider(
            ("POST", "/oauth/token/", {"open_id": "102", "refresh_token": "malo", "access_token": "x"}),
            ("GET", "/user/info/", user("101")),
        )
        with self.assertRaises(posts.HTTPException):
            systems.verify(1, acc)
        self.assertEqual(saved()["refresh"], "viejo")
        fake.routes[0] = ("POST", "/oauth/token/", {"open_id": "101", "refresh_token": "nuevo", "access_token": "x"})
        self.assertTrue(systems.verify(1, acc)["verified"])
        self.assertEqual(saved()["refresh"], "nuevo")

    def test_youtube_interrupted_upload_continues_same_session(self):
        fake = self.provider(
            ("POST", "oauth2.googleapis.com/token", {"access_token": "a"}),
            ("GET", "/channels", CHANNEL),
            ("POST", "/upload/youtube/v3/videos", (200, {}, {"location": "https://www.googleapis.com/upload/session"})),
            ("PUT", "/upload/session", [
                httpx.ReadTimeout("corte"),
                (308, {}, {"range": "bytes=0-99"}),
                {"id": "v1", "status": {"privacyStatus": "public"}},
            ]),
            ("GET", "/videos", {"items": [{"status": {"uploadStatus": "processed", "privacyStatus": "public"}}]}),
        )
        self.vid, acc = self.video(), self.account("YouTube", "canal")
        p = posts.draft(1, self.vid, acc, "Título", "Texto")["id"]
        posts.approval(1, p, 1, True)
        posts.publish(1, p, 2)
        from publicadorx import jobs

        jobs.drain(1)
        self.assertEqual(self.post(p)["status"], "unknown")
        self.advance(3)
        self.assertEqual(self.post(p)["status"], "sent")
        self.assertEqual(fake.count("POST", "/upload/youtube/v3/videos"), 1)
        resumed = [kw for m, u, kw in fake.calls if m == "PUT"][-1]
        self.assertTrue(resumed["headers"]["Content-Range"].startswith("bytes 100-"))

    def test_x(self):
        fake = self.provider(
            ("GET", "/users/me", {"data": {"id": "77", "name": "Yo", "username": "yo"}}),
            ("POST", "/media/upload/initialize", {"data": {"id": "m1"}}),
            ("POST", "/append", {"data": {}}),
            ("POST", "/finalize", {"data": {"processing_info": {"state": "succeeded"}}}),
            ("POST", "/tweets", (201, {"data": {"id": "t1"}})),
        )
        p = self.send("X")
        self.assertEqual(self.post(p)["permalink"], "https://x.com/i/web/status/t1")
        self.assertEqual(fake.sent("/tweets")["json"]["media"], {"media_ids": ["m1"]})

    def test_linkedin(self):
        fake = self.provider(
            ("GET", "/userinfo", {"sub": "77", "name": "Yo"}),
            ("POST", "initializeUpload", lambda u, kw: {"value": {
                "video": "urn:li:video:1", "uploadToken": "",
                "uploadInstructions": [{"firstByte": 0, "lastByte": kw["json"]["initializeUploadRequest"]["fileSizeBytes"] - 1, "uploadUrl": "https://www.linkedin.com/dms-uploads/x"}],
            }}),
            ("PUT", "dms-uploads", (200, {}, {"etag": '"e1"'})),
            ("POST", "finalizeUpload", {}),
            ("GET", "/videos/", {"status": "AVAILABLE"}),
            ("POST", "/posts", (201, {}, {"x-restli-id": "urn:li:share:9"})),
        )
        p = self.send("LinkedIn")
        self.assertEqual(self.post(p)["provider_id"], "urn:li:share:9")
        self.assertEqual(fake.sent("finalizeUpload")["json"]["finalizeUploadRequest"]["uploadedPartIds"], ["e1"])

    def test_threads_needs_public_url(self):
        self.provider(("GET", "/me", {"id": "77", "username": "yo"}))
        token = {"access": "a", "expires": time.time() + 50 * 86400}
        p = self.send("Threads", token=token)
        self.assertIn("PX_PUBLIC_URL", self.post(p)["result"])

    def test_upload_url_allowlist(self):
        for url in ("http://rupload.facebook.com/x", "https://malo.com/x", "https://rupload.facebook.com.malo.com/", "https://a@rupload.facebook.com/"):
            with self.assertRaises(Rejected):
                checked_upload(url, {"rupload.facebook.com"})
