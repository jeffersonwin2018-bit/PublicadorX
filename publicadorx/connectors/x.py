"""X con OAuth 2.0 PKCE y carga por bloques de la API v2. Es una API de pago por uso."""

import base64
import hashlib
import time
from urllib.parse import urlencode

from .base import (
    Connector,
    Option,
    Reauthorize,
    Rejected,
    Result,
    Retry,
    bearer,
    request,
)

API = "https://api.x.com/2"
SCOPES = "tweet.read tweet.write users.read media.write offline.access"
CHUNK = 4 * 1024**2


class X(Connector):
    provider = "x"
    networks = ("X",)
    pkce = True

    def authorize(self, client, state, verifier, redirect):
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()
        )
        return "https://x.com/i/oauth2/authorize?" + urlencode(
            {
                "response_type": "code",
                "client_id": client["key"],
                "redirect_uri": redirect,
                "scope": SCOPES,
                "state": state,
                "code_challenge": challenge.decode().rstrip("="),
                "code_challenge_method": "S256",
            }
        )

    @staticmethod
    def _token(client, **params):
        try:
            data = request(
                "POST",
                API + "/oauth2/token",
                auth=(client["key"], client["secret"]),
                data={"client_id": client["key"], **params},
            ).json()
        except Rejected as e:
            raise Reauthorize(f"X pide volver a autorizar la cuenta. {e}") from None
        return {
            "refresh": data["refresh_token"],
            "access": data["access_token"],
            "expires": time.time() + float(data["expires_in"]),
        }, data.get("scope", "").split()

    @staticmethod
    def _me(access):
        return request(
            "GET",
            API + "/users/me",
            headers=bearer(access),
            params={"user.fields": "profile_image_url,public_metrics"},
        ).json()["data"]

    @staticmethod
    def _option(me, token, granted):
        return Option(
            "X",
            me["name"],
            me["id"],
            token,
            handle=me["username"],
            avatar_url=me.get("profile_image_url", ""),
            scopes=granted,
            followers=me.get("public_metrics", {}).get("followers_count"),
        )

    def exchange(self, client, code, verifier, redirect):
        token, granted = self._token(
            client,
            grant_type="authorization_code",
            code=code,
            redirect_uri=redirect,
            code_verifier=verifier,
        )
        if missing := [s for s in SCOPES.split() if s not in granted]:
            raise Rejected("Faltan permisos de X: " + ", ".join(missing))
        return [[self._option(self._me(token["access"]), token, granted)]]

    def access(self, ctx, force=False):
        if not force and ctx.token.get("expires", 0) > time.time() + 300:
            return ctx.token["access"]
        ctx.token, _ = self._token(
            ctx.client, grant_type="refresh_token", refresh_token=ctx.token["refresh"]
        )
        ctx.save_token(ctx.token)
        return ctx.token["access"]

    def profile(self, ctx):
        me = self._me(self.access(ctx))
        if me["id"] != ctx.account["remote"]:
            raise Reauthorize("El permiso corresponde ahora a otra cuenta.")
        return self._option(me, ctx.token, ctx.account.get("scopes") or [])

    def publish(self, ctx):
        self.profile(ctx)
        head, size = bearer(self.access(ctx)), ctx.path.stat().st_size
        media = request(
            "POST",
            API + "/media/upload/initialize",
            headers=head,
            json={
                "media_type": "video/mp4",
                "total_bytes": size,
                "media_category": "tweet_video",
            },
        ).json()["data"]["id"]
        ctx.checkpoint("upload", media=media)
        with ctx.path.open("rb") as f:
            index = 0
            while block := f.read(CHUNK):
                request(
                    "POST",
                    f"{API}/media/upload/{media}/append",
                    headers=head,
                    timeout=300,
                    data={"segment_index": str(index)},
                    files={"media": ("video.mp4", block, "video/mp4")},
                )
                index += 1
        info = (
            request("POST", f"{API}/media/upload/{media}/finalize", headers=head)
            .json()["data"]
            .get("processing_info")
        )
        deadline = time.time() + 600
        while info and info["state"] not in ("succeeded", "failed"):
            if time.time() > deadline:
                raise Retry("X sigue procesando el video.", 180)
            time.sleep(min(float(info.get("check_after_secs", 5)), 30))
            info = (
                request(
                    "GET",
                    API + "/media/upload",
                    headers=head,
                    params={"media_id": media, "command": "STATUS"},
                )
                .json()["data"]
                .get("processing_info")
            )
        if info and info["state"] == "failed":
            raise Rejected("X no pudo procesar el video.")
        ctx.checkpoint("commit", media=media, at=time.time())
        tweet = request(
            "POST",
            API + "/tweets",
            headers=head,
            json={"text": ctx.text, "media": {"media_ids": [media]}},
        ).json()["data"]["id"]
        return Result("sent", "Publicado en X.", tweet, self._link(ctx, tweet))

    @staticmethod
    def _link(ctx, tweet):
        return f"https://x.com/{ctx.account.get('handle') or 'i/web'}/status/{tweet}"

    def reconcile(self, ctx, refs):
        """Busca en las publicaciones recientes la que lleva este mismo video."""
        data = request(
            "GET",
            f"{API}/users/{ctx.account['remote']}/tweets",
            headers=bearer(self.access(ctx)),
            params={
                "max_results": 10,
                "tweet.fields": "created_at,attachments",
                "expansions": "attachments.media_keys",
            },
        ).json()
        for tweet in data.get("data", []):
            keys = tweet.get("attachments", {}).get("media_keys", [])
            if any(k.endswith("_" + str(refs.get("media"))) for k in keys):
                return Result(
                    "sent", "Publicado en X.", tweet["id"], self._link(ctx, tweet["id"])
                )
        if time.time() - refs.get("at", time.time()) > 300:
            return Result("not_published", "X confirma que no se publicó.")
        return Result("unknown", "Aún no aparece en X.")

    def metrics(self, ctx, provider_id):
        m = request(
            "GET",
            f"{API}/tweets/{provider_id}",
            headers=bearer(self.access(ctx)),
            params={"tweet.fields": "public_metrics"},
        ).json()["data"]["public_metrics"]
        return {
            "views": m.get("impression_count"),
            "likes": m.get("like_count"),
            "comments": m.get("reply_count"),
            "shares": m.get("retweet_count", 0) + m.get("quote_count", 0),
            "saves": m.get("bookmark_count"),
        }
