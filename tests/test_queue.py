"""Cola persistente: envío en segundo plano, reintentos, reinicios y conciliación."""

import time
from unittest.mock import patch

import httpx

from publicadorx import jobs, posts
from publicadorx.db import db

from .base import Case

UP = "https://rupload.facebook.com/video-upload/v27.0/1"
IDENTITY = [
    ("GET", "/me", {"id": "1", "name": "Página", "instagram_business_account": {"id": "77", "username": "marca"}}),
    ("GET", "/debug_token", {"data": {"is_valid": True, "scopes": []}}),
]


def instagram(publish={"id": "900"}, status=None):
    return [
        ("POST", "/77/media_publish", publish),
        ("POST", "/77/media", {"id": "c1", "uri": UP}),
        ("POST", "rupload.facebook.com", {"success": True}),
        ("GET", "/c1", status or {"status_code": "FINISHED"}),
        ("GET", "/900", {"permalink": "https://www.instagram.com/reel/x/"}),
        *IDENTITY,
    ]


class Queue(Case):
    def ready(self, network="Instagram", remote="77", **kw):
        self.vid = self.video()
        self.acc = self.account(network, remote, **kw)
        p = posts.draft(1, self.vid, self.acc, "Hola", "Descripción", hashtags="#uno")["id"]
        posts.approval(1, p, 1, True)
        return p

    def attempts(self, p):
        return posts.detail(1, p)["attempts"]

    def test_success_and_no_second_send(self):
        fake = self.provider(*instagram())
        p = self.ready()
        self.assertEqual(posts.publish(1, p, 2)["status"], "queued")
        self.advance()
        row = self.post(p)
        self.assertEqual((row["status"], row["provider_id"]), ("sent", "900"))
        self.assertEqual(row["permalink"], "https://www.instagram.com/reel/x/")
        self.assertEqual(fake.sent("/77/media")["data"]["caption"], "Hola\n\nDescripción\n\n#uno")
        with self.assertRaises(posts.HTTPException):
            posts.publish(1, p, 2)
        self.advance(3)
        self.assertEqual(fake.count("POST", "media_publish"), 1)

    def test_timeout_after_commit_reconciles_instead_of_resending(self):
        fake = self.provider(*instagram(httpx.ReadTimeout("corte")))
        p = self.ready()
        posts.publish(1, p, 2)
        jobs.drain(1)
        self.assertEqual(self.post(p)["status"], "unknown")
        with self.assertRaises(posts.HTTPException):
            posts.publish(1, p, 2)
        fake.routes.insert(0, ("GET", "/c1", {"status_code": "PUBLISHED"}))
        fake.routes.insert(0, ("GET", "/77/media", {"data": [{"id": "900", "caption": "Hola\n\nDescripción\n\n#uno", "permalink": "https://www.instagram.com/reel/x/"}]}))
        self.advance()
        row = self.post(p)
        self.assertEqual((row["status"], row["provider_id"]), ("sent", "900"))
        self.assertEqual(fake.count("POST", "media_publish"), 1)

    def test_provider_confirms_nothing_published(self):
        fake = self.provider(*instagram(httpx.ReadTimeout("corte")))
        p = self.ready()
        posts.publish(1, p, 2)
        self.advance(2)
        self.assertEqual(self.post(p)["status"], "failed")
        # La aprobación sigue vigente: el propietario puede reintentar, un agente no.
        with self.assertRaises(posts.HTTPException):
            posts.publish(1, p, 2, "mcp:a")
        fake.routes[0] = ("POST", "/77/media_publish", {"id": "900"})
        posts.publish(1, p, 2)
        self.advance()
        self.assertEqual(self.post(p)["status"], "sent")

    def test_failure_before_commit_retries(self):
        fake = self.provider(("POST", "/77/media", [(503, {}), {"id": "c1", "uri": UP}]), *instagram())
        fake.routes[0], fake.routes[1] = fake.routes[1], fake.routes[0]
        p = self.ready()
        posts.publish(1, p, 2)
        jobs.drain(1)
        self.assertEqual(self.post(p)["status"], "queued")
        self.assertIn("Reintento", self.post(p)["result"])
        self.advance()
        self.assertEqual(self.post(p)["status"], "sent")
        self.assertEqual([a["outcome"] for a in self.attempts(p)], ["sent", "retry"])

    def test_retries_are_limited(self):
        self.provider(("POST", "/77/media", (503, {})), *instagram())
        p = self.ready()
        posts.publish(1, p, 2)
        self.advance(6)
        self.assertEqual(self.post(p)["status"], "failed")
        self.assertEqual(len(self.attempts(p)), 4)

    def test_expired_token_asks_for_authorization(self):
        self.provider(("GET", "/me", (400, {"error": {"code": 190, "message": "access_token=abc123 expired"}})))
        p = self.ready()
        posts.publish(1, p, 2)
        self.advance()
        row = self.post(p)
        self.assertEqual(row["status"], "failed")
        self.assertNotIn("abc123", row["result"])
        account = self.client().get("/api/1/state").json()["accounts"][0]
        self.assertEqual(account["status"], "reauthorize")

    def crash(self, p, phase):
        posts.publish(1, p, 2)
        job = jobs.Worker().claim(False)
        with db(write=True) as c:
            c.execute("UPDATE posts SET status='sending' WHERE id=?", (p,))
            c.execute(
                "INSERT INTO attempts(brand,post,approval,actor,phase,refs,started_at) VALUES(1,?,?,'owner',?,?,?)",
                (p, self.post(p)["approval"], phase, jobs.seal({"container": "c1"}), time.time()),
            )
        self.assertEqual(job["kind"], "publish")
        self.assertTrue(jobs.Worker().lease())

    def test_restart_before_commit_resumes(self):
        fake = self.provider(*instagram())
        p = self.ready()
        self.crash(p, "upload")
        self.assertEqual(self.post(p)["status"], "queued")
        self.advance()
        self.assertEqual(self.post(p)["status"], "sent")
        self.assertEqual(fake.count("POST", "media_publish"), 1)

    def test_restart_after_commit_never_resends(self):
        fake = self.provider(
            ("GET", "/c1", {"status_code": "PUBLISHED"}),
            ("GET", "/77/media", {"data": []}),
            *instagram(),
        )
        p = self.ready()
        self.crash(p, "commit")
        self.assertEqual(self.post(p)["status"], "unknown")
        self.advance()
        self.assertEqual(self.post(p)["status"], "sent")
        self.assertEqual(fake.count("POST", ""), 0)

    def test_only_one_worker_leads(self):
        first, second = jobs.Worker(), jobs.Worker()
        self.assertTrue(first.lease())
        self.assertFalse(second.lease())
        with patch.object(jobs.time, "time", return_value=time.time() + jobs.LEASE + 1):
            self.assertTrue(second.lease())
            self.assertFalse(first.lease())

    def test_schedule_runs_on_time_and_late_schedule_waits_for_owner(self):
        self.provider(*instagram())
        p = self.ready()
        soon = time.time() + 3600
        when = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(soon))
        r = posts.schedule(1, p, 2, when)
        self.assertAlmostEqual(r["scheduled_at"], soon, delta=1)
        jobs.drain()
        self.assertEqual(self.post(p)["status"], "scheduled")
        with patch.object(jobs.time, "time", return_value=soon + 5):
            jobs.drain(1)
        self.assertEqual(self.post(p)["status"], "sent")

    def test_missed_schedule(self):
        fake = self.provider()
        p = self.ready()
        posts.schedule(1, p, 2, time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() + 600)))
        with patch.object(jobs.time, "time", return_value=time.time() + 5 * 3600):
            jobs.drain(1)
        self.assertEqual(self.post(p)["status"], "approved")
        self.assertIn("apagado", self.post(p)["result"])
        self.assertEqual(fake.calls, [])

    def test_schedule_uses_system_timezone(self):
        from publicadorx import systems

        p = self.ready()
        systems.update(1, profile={"timezone": "America/Lima"})
        year = time.gmtime().tm_year + 1
        r = posts.schedule(1, p, 2, f"{year}-01-05T10:00")
        self.assertEqual(time.gmtime(r["scheduled_at"]).tm_hour, 15)
        for bad in ("ayer", "2020-01-01T10:00", "2999-01-01T10:00"):
            with self.assertRaises(posts.HTTPException):
                posts.schedule(1, p, 2, bad)
        posts.unschedule(1, p)
        self.assertEqual(self.post(p)["status"], "approved")

    def test_one_network_failing_does_not_stop_the_other(self):
        self.provider(
            ("POST", "/1/video_reels", (400, {"error": {"code": 100, "message": "Formato"}})),
            *instagram(),
        )
        p = self.ready()
        fb = self.account("Facebook", "1")
        q = posts.draft(1, self.vid, fb, "Hola", "Otra")["id"]
        posts.approval(1, q, 1, True)
        posts.publish(1, q, 2)
        posts.publish(1, p, 2)
        self.advance(2)
        self.assertEqual(self.post(q)["status"], "failed")
        self.assertIn("Formato", self.post(q)["result"])
        self.assertEqual(self.post(p)["status"], "sent")

    def test_owner_resolves_unknown(self):
        self.provider(*instagram(httpx.ReadTimeout("corte"), {"status_code": "FINISHED"}))
        p = self.ready()
        posts.publish(1, p, 2)
        jobs.drain(1)
        posts.resolve(1, p, True, "https://www.instagram.com/reel/y/")
        self.advance()
        self.assertEqual(self.post(p)["status"], "sent")
