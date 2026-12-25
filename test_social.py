import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi.testclient import TestClient

import app
import core
import social


def response(data):
    return httpx.Response(
        200, json=data, request=httpx.Request("POST", "https://example.invalid")
    )


class Connections(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(core, "ROOT", Path(tmp)))
        core.init()
        self.video = Path(tmp) / "sample.mp4"
        self.video.write_bytes(b"test media")
        self.token = secrets.token_urlsafe()

    def test_oauth_and_approval(self):
        with TestClient(
            app.app, base_url="http://127.0.0.1:8765", headers={"X-PX": "studio"}
        ) as web:
            web.post(
                "/api/login", json={"password": secrets.token_hex()}
            ).raise_for_status()
            self.assertEqual(
                web.get("/api/2/state").json()["networks"],
                ["Facebook", "Instagram", "TikTok", "YouTube"],
            )
            self.assertEqual(
                web.post(
                    "/api/2/demo", json={"network": "X", "label": "test"}
                ).status_code,
                422,
            )
            for provider in ("meta", "tiktok"):
                prefix = "/api/2/social/" + provider
                web.post(
                    prefix + "/client", json={"key": "123", "secret": self.token}
                ).raise_for_status()
                self.assertEqual(
                    web.post("/api/1/social/" + provider + "/connect").status_code, 422
                )
                url = web.post(prefix + "/connect").json()
                self.assertNotIn(self.token, url)
                params = parse_qs(urlsplit(url).query)
                self.assertEqual(params["redirect_uri"], [social.REDIRECT[provider]])
                callback = (
                    "/oauth/" + provider + "?code=test&state=" + params["state"][0]
                )
                with (
                    patch.object(httpx, "get") as get,
                    patch.object(httpx, "post") as post,
                ):
                    if provider == "meta":
                        get.side_effect = [
                            response({"access_token": self.token}),
                            response({"access_token": self.token}),
                            response(
                                {
                                    "data": [
                                        {"id": "other", "name": "No Instagram"},
                                        {
                                            "id": "77",
                                            "name": "Ventas",
                                            "access_token": self.token,
                                            "instagram_business_account": {
                                                "id": "78",
                                                "username": "ventas",
                                            },
                                        },
                                    ]
                                }
                            ),
                        ]
                    else:
                        post.return_value = response(
                            {
                                "scope": "user.info.basic,video.upload",
                                "refresh_token": self.token,
                                "open_id": "79",
                                "access_token": self.token,
                            }
                        )
                        get.return_value = response(
                            {
                                "data": {
                                    "user": {"open_id": "79", "display_name": "Ventas"}
                                }
                            }
                        )
                    r = web.get(callback, follow_redirects=False)
                self.assertEqual(r.status_code, 307)
                self.assertEqual(web.get(callback).status_code, 400)
                ticket = r.headers["location"].split("/")[-1]
                body = {"ticket": ticket}
                self.assertEqual(
                    web.post("/api/1/selection", json=body).status_code, 404
                )
                options = web.post("/api/2/selection", json=body)
                self.assertNotIn(self.token, options.text)
                self.assertEqual(len(options.json()), 1)
                body["index"] = 0
                web.post("/api/2/selection", json=body).raise_for_status()
                self.assertEqual(
                    web.post("/api/2/selection", json=body).status_code, 404
                )
            self.assertEqual(core.state(1)["accounts"], [])
            accounts = core.state(2)["accounts"]
            self.assertEqual(
                {a["network"] for a in accounts}, {"Facebook", "Instagram", "TikTok"}
            )
            self.assertNotIn(self.token, web.get("/api/2/state").text)
            with core.db() as c:
                c.execute("INSERT INTO videos VALUES('sample',2,'Video',1,200,300)")
            with (
                patch.object(social, "meta_upload", return_value="OK") as meta,
                patch.object(social, "tiktok_inbox", return_value="OK") as inbox,
                patch.object(
                    social,
                    "tiktok_token",
                    return_value={
                        "open_id": "79",
                        "access_token": self.token,
                        "refresh_token": self.token,
                    },
                ),
            ):
                for a in accounts:
                    p = core.draft(2, "sample", a["id"], "Hola", "Descripción")["id"]
                    self.assertEqual(
                        web.post(
                            "/api/2/publish", json={"post": p, "revision": 1}
                        ).status_code,
                        409,
                    )
                    core.approval(2, p, 1, True)
                    result = core.publish(2, p, 2)
                    self.assertEqual(
                        result["status"],
                        "inbox" if a["network"] == "TikTok" else "sent",
                    )
                self.assertEqual(meta.call_count, 2)
                inbox.assert_called_once()

    def test_meta_reels(self):
        uri = "https://rupload.facebook.com/video"
        with (
            patch.object(social, "graph") as graph,
            patch.object(httpx, "post") as post,
        ):
            graph.side_effect = [
                {"id": "1"},
                {"instagram_business_account": {"id": "2"}},
                {"status_code": "FINISHED"},
            ]
            post.side_effect = [
                response(d)
                for d in [
                    {"upload_url": uri, "video_id": "3"},
                    {"success": True},
                    {"success": True},
                    {"uri": uri, "id": "4"},
                    {"success": True},
                    {"id": "5"},
                ]
            ]
            for provider, remote in (("Facebook", "1"), ("Instagram", "2")):
                self.assertIn(
                    provider,
                    social.meta_upload(
                        provider, self.token, remote, self.video, "Título", "Texto"
                    ),
                )
            self.assertEqual(
                post.call_args_list[2].kwargs["data"]["description"], "Título\n\nTexto"
            )
            self.assertEqual(
                post.call_args_list[3].kwargs["data"]["caption"], "Título\n\nTexto"
            )
            self.assertEqual(post.call_args_list[5].kwargs["data"]["creation_id"], "4")

    def test_wrong_page(self):
        with (
            patch.object(social, "graph", return_value={"id": "2"}),
            patch.object(httpx, "post") as post,
        ):
            with self.assertRaises(ValueError):
                social.meta_upload(
                    "Facebook", self.token, "1", self.video, "Título", "Texto"
                )
            post.assert_not_called()

    def test_inbox_chunks(self):
        size = 21 * 1024**2
        with self.video.open("wb") as f:
            f.truncate(size)
        with patch.object(httpx, "post") as post, patch.object(httpx, "put") as put:
            post.return_value = response(
                {
                    "data": {
                        "upload_url": "https://open-upload.tiktokapis.com/video",
                        "publish_id": "abc",
                    }
                }
            )
            self.assertIn("abc", social.tiktok_inbox(self.token, self.video))
            self.assertEqual(put.call_count, 2)
            self.assertEqual(
                put.call_args.kwargs["headers"]["Content-Range"],
                f"bytes {10 * 1024**2}-{size - 1}/{size}",
            )
            self.assertIn("/inbox/", post.call_args.args[0])

    def test_meta_localhost_config_and_isolation(self):
        web = TestClient(
            app.app, base_url="http://127.0.0.1:8765", headers={"X-PX": "studio"}
        )
        web.post(
            "/api/login", json={"password": secrets.token_hex()}
        ).raise_for_status()
        self.assertEqual(core.state(1)["networks"], core.state(2)["networks"])
        web.post(
            "/api/2/social/meta/client",
            json={"key": "123", "config_id": "456", "secret": self.token},
        ).raise_for_status()
        url = web.post("/api/2/social/meta/connect").json()
        params = parse_qs(urlsplit(url).query)
        self.assertEqual(params["config_id"], ["456"])
        self.assertNotIn("scope", params)
        callback = (
            "http://localhost:8765/oauth/meta?code=example&state=" + params["state"][0]
        )
        group = [
            ("Facebook", "Página", "1", self.token),
            ("Instagram", "@ventas", "2", self.token),
        ]
        with patch.object(social, "meta_options", return_value=[group]):
            resp = web.get(callback, follow_redirects=False)
            self.assertEqual(
                resp.headers["location"], callback.replace("localhost", "127.0.0.1")
            )
            resp = web.get(resp.headers["location"], follow_redirects=False)
        ticket = resp.headers["location"].split("/")[-1]
        web.post(
            "/api/2/selection", json={"ticket": ticket, "index": 0}
        ).raise_for_status()
        web.post("/api/1/reuse/meta", json={"source": 2}).raise_for_status()
        self.assertEqual(core.social_client(1, "meta"), core.social_client(2, "meta"))
        with self.assertRaises(app.HTTPException) as e:
            core.add_accounts(1, [("Facebook", "Otra", "3", self.token), group[1]])
        self.assertEqual(e.exception.status_code, 409)
        self.assertEqual(core.state(1)["accounts"], [])
        with (
            patch.object(social, "graph", return_value={"id": "1"}),
            patch.object(httpx, "post") as send,
        ):
            self.assertTrue(web.post("/api/2/verify/1").json()["verified"])
            self.assertEqual(web.post("/api/1/verify/1").status_code, 404)
            self.assertEqual(web.post("/api/2/verify/2").status_code, 502)
            send.assert_not_called()

    def test_youtube_needs_explicit_selection(self):
        web = TestClient(
            app.app, base_url="http://127.0.0.1:8765", headers={"X-PX": "studio"}
        )
        web.post(
            "/api/login", json={"password": secrets.token_hex()}
        ).raise_for_status()
        core.set_google_client(
            2,
            {
                "client_id": "test.apps.googleusercontent.com",
                "client_secret": self.token,
            },
        )
        params = parse_qs(urlsplit(web.post("/api/2/youtube").json()).query)
        with patch.object(
            app.youtube, "exchange", return_value=("canal", "Ventas", self.token)
        ):
            resp = web.get(
                "/oauth/callback?code=example&state=" + params["state"][0],
                follow_redirects=False,
            )
        self.assertEqual(core.state(2)["accounts"], [])
        ticket = resp.headers["location"].split("/")[-1]
        web.post(
            "/api/2/selection", json={"ticket": ticket, "index": 0}
        ).raise_for_status()
        with (
            patch.object(
                app.youtube, "token", return_value={"access_token": self.token}
            ),
            patch.object(app.youtube, "channel", return_value=("canal", "Ventas")),
            patch.object(app.youtube, "upload") as send,
        ):
            self.assertTrue(web.post("/api/2/verify/1").json()["verified"])
            send.assert_not_called()

    def test_verification_rotates_only_matching_tiktok_refresh_token(self):
        core.set_social_client(1, "tiktok", "app", self.token)
        core.add_account(1, "TikTok", "Personal", "101", self.token)

        def saved():
            with core.db() as c:
                return (
                    core.vault()
                    .decrypt(
                        c.execute("SELECT token FROM accounts WHERE id=1").fetchone()[0]
                    )
                    .decode()
                )

        with (
            patch.object(social, "tiktok_token") as refresh,
            patch.object(social, "tiktok_inbox") as send,
        ):
            refresh.return_value = {
                "open_id": "102",
                "refresh_token": "wrong",
                "access_token": "test",
            }
            with self.assertRaises(app.HTTPException) as error:
                core.verify_account(1, 1)
            self.assertEqual(error.exception.status_code, 502)
            self.assertEqual(saved(), self.token)
            refresh.return_value = {
                "open_id": "101",
                "refresh_token": "new",
                "access_token": "test",
            }
            self.assertTrue(core.verify_account(1, 1)["verified"])
            self.assertEqual(saved(), "new")
            send.assert_not_called()

    def test_different_session_or_changed_client_cannot_link(self):
        web = TestClient(
            app.app, base_url="http://127.0.0.1:8765", headers={"X-PX": "studio"}
        )
        password = secrets.token_hex()
        web.post("/api/login", json={"password": password}).raise_for_status()
        core.set_social_client(1, "meta", "123", self.token, "456")
        url = web.post("/api/1/social/meta/connect").json()
        params = parse_qs(urlsplit(url).query)
        callback = "/oauth/meta?code=example&state=" + params["state"][0]
        group = [
            ("Facebook", "Página", "1", self.token),
            ("Instagram", "@personal", "2", self.token),
        ]
        with patch.object(social, "meta_options", return_value=[group]):
            resp = web.get(callback, follow_redirects=False)
        ticket = resp.headers["location"].split("/")[-1]
        body = {"ticket": ticket, "index": 0}
        other = TestClient(
            app.app, base_url="http://127.0.0.1:8765", headers={"X-PX": "studio"}
        )
        other.post("/api/login", json={"password": password}).raise_for_status()
        self.assertEqual(other.post("/api/1/selection", json=body).status_code, 404)
        core.set_social_client(1, "meta", "123", self.token, "457")
        self.assertEqual(web.post("/api/1/selection", json=body).status_code, 409)
        self.assertEqual(core.state(1)["accounts"], [])
