"""Threads. Su API descarga el video desde una URL pública: necesita PX_PUBLIC_URL."""

import time
from urllib.parse import urlencode

from .base import (
    Connector,
    Option,
    Reauthorize,
    Rejected,
    Result,
    Retry,
    Uncertain,
    bearer,
    request,
)

API = "https://graph.threads.net"
V1 = API + "/v1.0"
SCOPES = ["threads_basic", "threads_content_publish"]


class Threads(Connector):
    provider = "threads"
    networks = ("Threads",)

    def authorize(self, client, state, verifier, redirect):
        scopes = SCOPES + (
            ["threads_manage_insights"] if client.get("metrics") else []
        )
        return "https://threads.net/oauth/authorize?" + urlencode(
            {
                "client_id": client["key"],
                "redirect_uri": redirect,
                "scope": ",".join(scopes),
                "response_type": "code",
                "state": state,
            }
        )

    @staticmethod
    def _me(access):
        return request(
            "GET",
            V1 + "/me",
            headers=bearer(access),
            params={"fields": "id,username,name,threads_profile_picture_url"},
        ).json()

    @staticmethod
    def _option(me, token, granted):
        return Option(
            "Threads",
            "@" + me["username"],
            me["id"],
            token,
            handle=me["username"],
            avatar_url=me.get("threads_profile_picture_url", ""),
            scopes=granted,
            expires_at=token["expires"],
        )

    def exchange(self, client, code, verifier, redirect):
        short = request(
            "POST",
            API + "/oauth/access_token",
            data={
                "client_id": client["key"],
                "client_secret": client["secret"],
                "grant_type": "authorization_code",
                "redirect_uri": redirect,
                "code": code,
            },
        ).json()["access_token"]
        data = request(
            "GET",
            API + "/access_token",
            params={
                "grant_type": "th_exchange_token",
                "client_secret": client["secret"],
                "access_token": short,
            },
        ).json()
        token = self._pack(data)
        granted = SCOPES + (
            ["threads_manage_insights"] if client.get("metrics") else []
        )
        return [[self._option(self._me(token["access"]), token, granted)]]

    @staticmethod
    def _pack(data):
        return {
            "access": data["access_token"],
            "expires": time.time() + float(data["expires_in"]),
        }

    def access(self, ctx):
        left = ctx.token["expires"] - time.time()
        if left <= 0:
            raise Reauthorize("El permiso de Threads caducó. Vuelve a vincular.")
        if left < 20 * 86400:
            data = request(
                "GET",
                API + "/refresh_access_token",
                params={
                    "grant_type": "th_refresh_token",
                    "access_token": ctx.token["access"],
                },
            ).json()
            ctx.token = self._pack(data)
            ctx.save_token(ctx.token)
        return ctx.token["access"]

    def profile(self, ctx):
        me = self._me(self.access(ctx))
        if me["id"] != ctx.account["remote"]:
            raise Reauthorize("El permiso corresponde ahora a otra cuenta.")
        return self._option(me, ctx.token, ctx.account.get("scopes") or [])

    def publish(self, ctx):
        self.profile(ctx)
        url = ctx.media_url() if ctx.media_url else None
        if not url:
            raise Rejected(
                "Threads solo acepta videos desde una URL pública. Configura PX_PUBLIC_URL en un servidor con HTTPS."
            )
        head, user = bearer(self.access(ctx)), ctx.account["remote"]
        container = request(
            "POST",
            f"{V1}/{user}/threads",
            headers=head,
            data={"media_type": "VIDEO", "video_url": url, "text": ctx.text},
        ).json()["id"]
        ctx.checkpoint("upload", container=container)
        for _ in range(60):
            state = self._status(head, container)
            if state["status"] == "FINISHED":
                break
            if state["status"] in ("ERROR", "EXPIRED"):
                raise Rejected(
                    f"Threads rechazó el video: {state.get('error_message', state['status'])}"
                )
            time.sleep(5)
        else:
            raise Retry("Threads sigue procesando el video.", 120)
        ctx.checkpoint("commit", container=container)
        post = request(
            "POST",
            f"{V1}/{user}/threads_publish",
            headers=head,
            data={"creation_id": container},
        ).json()["id"]
        # Ya está publicado: un fallo al leer el enlace no puede convertirse en «no publicado».
        try:
            link = (
                request(
                    "GET", f"{V1}/{post}", headers=head, params={"fields": "permalink"}
                )
                .json()
                .get("permalink", "")
            )
        except (Rejected, Retry, Uncertain):
            link = ""
        return Result("sent", "Publicado en Threads.", post, link)

    @staticmethod
    def _status(head, container):
        return request(
            "GET",
            f"{V1}/{container}",
            headers=head,
            params={"fields": "status,error_message"},
        ).json()

    def reconcile(self, ctx, refs):
        head = bearer(self.access(ctx))
        state = self._status(head, refs["container"])["status"]
        if state == "PUBLISHED":
            recent = request(
                "GET",
                f"{V1}/{ctx.account['remote']}/threads",
                headers=head,
                params={"fields": "id,text,permalink", "limit": 10},
            ).json()["data"]
            match = next(
                (m for m in recent if m.get("text", "").strip() == ctx.text.strip()),
                {},
            )
            return Result(
                "sent",
                "Publicado en Threads.",
                match.get("id", ""),
                match.get("permalink", ""),
            )
        if state in ("FINISHED", "ERROR", "EXPIRED"):
            return Result("not_published", "Threads confirma que no se publicó.")
        return Result("processing", "Threads sigue procesando el video.")

    def metrics(self, ctx, provider_id):
        if "threads_manage_insights" not in ctx.account["scopes"]:
            raise Rejected("Falta el permiso threads_manage_insights.")
        data = request(
            "GET",
            f"{V1}/{provider_id}/insights",
            headers=bearer(self.access(ctx)),
            params={"metric": "views,likes,replies,reposts,quotes"},
        ).json()["data"]
        v = {m["name"]: m["values"][0]["value"] for m in data}
        return {
            "views": v.get("views"),
            "likes": v.get("likes"),
            "comments": v.get("replies"),
            "shares": v.get("reposts", 0) + v.get("quotes", 0),
        }
