"""Aprobación, aislamiento entre sistemas y protección contra doble envío."""

import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException

from publicadorx import jobs, posts, systems
from publicadorx.db import db

from .base import Case, sample


class Approval(Case):
    def setUp(self):
        super().setUp()
        self.vid = self.video()
        self.acc = self.account("Instagram")

    def approved(self, **kw):
        p = posts.draft(1, self.vid, self.acc, "Hola", "Descripción", **kw)["id"]
        self.assertEqual(posts.approval(1, p, 1, True)["revision"], 2)
        return p

    def fails(self, code, fn, *args, **kw):
        with self.assertRaises(HTTPException) as e:
            fn(*args, **kw)
        self.assertEqual(e.exception.status_code, code, e.exception.detail)
        return e.exception.detail

    def test_pending_content_cannot_be_sent(self):
        p = posts.draft(1, self.vid, self.acc, "Hola", "", actor="mcp:a")["id"]
        self.fails(409, posts.publish, 1, p, 1)
        self.fails(409, posts.publish, 1, p, 1, "mcp:a")
        self.fails(409, posts.schedule, 1, p, 1, "2030-01-01T10:00")

    def test_every_edit_drops_approval(self):
        changes = [
            {"title": "Otro"},
            {"description": "Otra"},
            {"hashtags": "#nuevo"},
            {"options": {"share_to_feed": False}},
            {},  # Guardar sin cambios también exige volver a aprobar.
        ]
        p = self.approved()
        revision = 2
        for change in changes:
            data = {"title": "Hola", "description": "Descripción", **change}
            r = posts.draft(1, self.vid, self.acc, revision=revision, **data)
            self.assertEqual(r["status"], "review")
            self.fails(409, posts.publish, 1, p, revision)
            self.fails(409, posts.publish, 1, p, r["revision"])
            revision = posts.approval(1, p, r["revision"], True)["revision"]
        with db() as c:
            alive = c.execute(
                "SELECT count(*) FROM approvals WHERE post=? AND revoked_at IS NULL", (p,)
            ).fetchone()[0]
        self.assertEqual(alive, 1)

    def test_editing_cancels_schedule(self):
        p = self.approved()
        posts.schedule(1, p, 2, time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() + 7200)))
        posts.draft(1, self.vid, self.acc, "Editado", "", revision=2)
        self.advance()
        self.assertEqual(self.post(p)["status"], "review")
        self.assertIsNone(self.post(p)["scheduled_at"])

    def test_database_enforces_approval(self):
        """Aunque el código fallara, SQLite rechaza saltarse la aprobación."""
        p = posts.draft(1, self.vid, self.acc, "Hola", "")["id"]
        q = self.approved_other()
        attempts = [
            ("UPDATE posts SET status='approved' WHERE id=?", (p,)),
            ("UPDATE posts SET status='queued' WHERE id=?", (p,)),
            ("UPDATE posts SET status='sending' WHERE id=?", (p,)),
            # Tomar la aprobación de otra publicación.
            (
                "UPDATE posts SET status='approved',approval=(SELECT approval FROM posts WHERE id=?) WHERE id=?",
                (q, p),
            ),
            ("UPDATE posts SET title='Otro' WHERE id=?", (q,)),
            ("UPDATE posts SET options='{\"x\":1}' WHERE id=?", (q,)),
            ("UPDATE posts SET account=999 WHERE id=?", (q,)),
            ("UPDATE posts SET brand=2 WHERE id=?", (q,)),
            ("UPDATE approvals SET title='Otro' WHERE post=?", (q,)),
            ("UPDATE audit SET action='nada'", ()),
            (
                "INSERT INTO posts(brand,video,account,status,revision) VALUES(1,?,?,'approved',1)",
                (self.vid, self.acc),
            ),
            (
                "INSERT INTO posts(brand,video,account,status,revision) VALUES(2,?,?,'draft',1)",
                (self.vid, self.acc),
            ),
        ]
        for sql, args in attempts:
            with self.subTest(sql), self.assertRaises(sqlite3.IntegrityError), db() as c:
                c.execute(sql, args)
        # Cambiar la cuenta o el archivo después de aprobar también bloquea el envío.
        for sql in (
            "UPDATE accounts SET remote='otra' WHERE id=(SELECT account FROM posts WHERE id=?)",
            "UPDATE videos SET sha256='otro' WHERE id=(SELECT video FROM posts WHERE id=?)",
        ):
            with db() as c:
                c.execute(sql, (q,))
            self.fails(409, posts.publish, 1, q, 2)

    def approved_other(self):
        acc = self.account("Facebook", "88")
        q = posts.draft(1, self.vid, acc, "Otra", "")["id"]
        posts.approval(1, q, 1, True)
        return q

    def test_systems_are_isolated(self):
        p = self.approved()
        self.fails(404, posts.publish, 2, p, 2)
        self.fails(404, posts.approval, 2, p, 2, False)
        self.fails(404, posts.draft, 2, self.vid, self.acc, "Hola", "")
        self.fails(404, posts.draft, 1, self.vid, self.account("Facebook", "9", 2), "Hola", "")
        self.fails(404, posts.detail, 2, p)
        self.fails(404, systems.verify, 2, self.acc)
        web = self.client()
        for path in ("", "/thumb", "/detail", "/srt"):
            r = web.get(f"/api/2/videos/{self.vid}{path}")
            self.assertEqual(r.status_code, 404, path)
        self.assertEqual(web.get("/api/2/state").json()["posts"], [])

    def test_same_social_account_in_two_systems(self):
        self.fails(409, self.account, "Instagram", "77", 2)

    def test_double_publish_race(self):
        web = self.client()
        web.post("/api/1/demo", json={"network": "TikTok", "label": "Demo"}).raise_for_status()
        acc = web.get("/api/1/state").json()["accounts"][-1]["id"]
        p = web.post("/api/1/draft", json={"video": self.vid, "account": acc, "title": "Hola"}).json()
        web.post("/api/1/approval", json={"post": p["id"], "revision": 1, "approve": True}).raise_for_status()
        body = {"post": p["id"], "revision": 2}
        with ThreadPoolExecutor(2) as pool:
            codes = pool.map(lambda _: web.post("/api/1/publish", json=body).status_code, range(2))
        self.assertEqual(sorted(codes), [200, 409])
        self.assertEqual(self.post(p["id"])["status"], "simulated")

    def test_altered_file_is_not_sent(self):
        fake = self.provider()
        p = self.approved()
        with (systems.settings.root / jobs.media.get(1, self.vid)["path"]).open("ab") as f:
            f.write(b"x")
        posts.publish(1, p, 2)
        self.advance()
        self.assertEqual(self.post(p)["status"], "failed")
        self.assertIn("ya no es el que aprobaste", self.post(p)["result"])
        self.assertEqual(fake.calls, [])

    def test_blocking_problems_prevent_approval(self):
        p = posts.draft(1, self.vid, self.account("YouTube", "canal"), "", "Sin título")["id"]
        self.assertIn("título", self.fails(422, posts.approval, 1, p, 1, True))
        self.fails(422, posts.draft, 1, self.vid, self.acc, "a", "b" * 2300)

    def test_unlink_withdraws_approvals(self):
        p = self.approved()
        systems.unlink(1, self.acc)
        self.assertEqual(self.post(p)["status"], "review")
        self.fails(422, posts.approval, 1, p, 2, True)
        with db() as c:
            self.assertIsNone(c.execute("SELECT token FROM accounts WHERE id=?", (self.acc,)).fetchone()[0])

    def test_discard_keeps_history(self):
        p = self.approved()
        self.fails(409, posts.discard, 1, p)
        posts.approval(1, p, 2, False)
        posts.discard(1, p)
        self.fails(404, posts.detail, 1, p)

    def test_invalid_file(self):
        web = self.client()
        r = web.post("/api/1/videos", files={"file": ("malo.mp4", b"invalid")})
        self.assertEqual(r.status_code, 422)
        r = web.post("/api/1/videos", files={"file": ("lista.mp4", b"#EXTM3U\n#EXTINF:1,\nfile:///etc/passwd\n")})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(list((systems.settings.root / "media/1").glob("*")).__len__(), 1)
        r = web.post("/api/1/videos", files={"file": ("ok.mp4", sample().read_bytes())})
        self.assertEqual(web.get("/api/1/videos/" + r.json()).content, sample().read_bytes())


