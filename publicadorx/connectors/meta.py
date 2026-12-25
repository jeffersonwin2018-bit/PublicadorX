"""Facebook Pages e Instagram profesional con Facebook Login for Business."""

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
    checked_upload,
    request,
)

# v27.0 se publicó el 4 de noviembre de 2026. v24.0, usada antes, caducó el 6 de octubre de 2026.
VERSION = "v27.0"
GRAPH = f"https://graph.facebook.com/{VERSION}"
SCOPES = [
    "pages_show_list",
    "pages_read_engagement",
    "pages_manage_posts",
    "instagram_basic",
    "instagram_content_publish",
]
INSIGHTS = ["instagram_manage_insights", "read_insights"]
UPLOAD = {"rupload.facebook.com"}
POLL = 5


def graph(resource, token, fields=None, **params):
    if fields:
        params["fields"] = fields
    return request(
        "GET", f"{GRAPH}/{resource}", headers=bearer(token), params=params
    ).json()


def post(resource, token, **data):
    return request(
        "POST", f"{GRAPH}/{resource}", headers=bearer(token), data=data, timeout=60
    ).json()


class Meta(Connector):
    provider = "meta"
    networks = ("Facebook", "Instagram")

    def authorize(self, client, state, verifier, redirect):
        params = {
            "client_id": client["key"],
            "state": state,
            "redirect_uri": redirect,
            "response_type": "code",
        }
        if client.get("config_id"):
            params["config_id"] = client["config_id"]
        else:
            params["scope"] = ",".join(
                SCOPES + (INSIGHTS if client.get("metrics") else [])
            )
        return f"https://www.facebook.com/{VERSION}/dialog/oauth?" + urlencode(params)

    def exchange(self, client, code, verifier, redirect):
        app = {"client_id": client["key"], "client_secret": client["secret"]}

        def token(**args):
            return request(
                "GET", GRAPH + "/oauth/access_token", params={**app, **args}
            ).json()["access_token"]

        short = token(redirect_uri=redirect, code=code)
        user = token(grant_type="fb_exchange_token", fb_exchange_token=short)
        granted = [
            p["permission"]
            for p in graph("me/permissions", user)["data"]
            if p["status"] == "granted"
        ]
        missing = [s for s in SCOPES[:3] if s not in granted]
        if missing:
            raise Rejected("Faltan permisos de Meta: " + ", ".join(missing))
        options, after = [], None
        for _ in range(10):
            page = graph(
                "me/accounts",
                user,
                "id,name,access_token,picture{url},followers_count,"
                "instagram_business_account{id,username,name,profile_picture_url,followers_count}",
                limit=100,
                **({"after": after} if after else {}),
            )
            for item in page["data"]:
                if item.get("access_token"):
                    options.append(self._pair(item, granted))
            paging = page.get("paging", {})
            after = (
                paging.get("cursors", {}).get("after") if paging.get("next") else None
            )
            if not after:
                break
        return options

    @staticmethod
    def _pair(page, granted):
        token = {"access": page["access_token"]}
        group = [
            Option(
                "Facebook",
                page["name"],
                page["id"],
                token,
                avatar_url=page.get("picture", {}).get("data", {}).get("url", ""),
                scopes=granted,
                followers=page.get("followers_count"),
            )
        ]
        ig = page.get("instagram_business_account")
        if ig and "instagram_content_publish" in granted:
            group.append(
                Option(
                    "Instagram",
                    "@" + ig["username"],
                    ig["id"],
                    token,
                    handle=ig["username"],
                    avatar_url=ig.get("profile_picture_url", ""),
                    scopes=granted,
                    followers=ig.get("followers_count"),
                )
            )
        return group

    def profile(self, ctx):
        network, remote = ctx.account["network"], ctx.account["remote"]
        page = graph(
            "me",
            ctx.token["access"],
            "id,name,picture{url},followers_count,"
            "instagram_business_account{id,username,profile_picture_url,followers_count}",
        )
        item = (
            page if network == "Facebook" else page.get("instagram_business_account")
        )
        if not item or item["id"] != remote:
            raise Reauthorize("La cuenta de Meta ya no coincide con la vinculada.")
        scopes, expires = [], None
        if ctx.client:
            info = graph(
                "debug_token",
                f"{ctx.client['key']}|{ctx.client['secret']}",
                input_token=ctx.token["access"],
            )["data"]
            if not info.get("is_valid"):
                raise Reauthorize("Meta indica que el permiso ya no es válido.")
            scopes = info.get("scopes", [])
            # Los tokens de Página no caducan, pero el acceso a datos sí (90 días).
            expires = (
                info.get("expires_at") or info.get("data_access_expires_at") or None
            )
        if network == "Facebook":
            return Option(
                network,
                item["name"],
                remote,
                ctx.token,
                avatar_url=item.get("picture", {}).get("data", {}).get("url", ""),
                scopes=scopes,
                expires_at=expires,
                followers=item.get("followers_count"),
            )
        return Option(
            network,
            "@" + item["username"],
            remote,
            ctx.token,
            handle=item["username"],
            avatar_url=item.get("profile_picture_url", ""),
            scopes=scopes,
            expires_at=expires,
            followers=item.get("followers_count"),
        )

    # ------------------------------------------------------------ publicación

    def _send_file(self, ctx, url):
        token, size = ctx.token["access"], ctx.path.stat().st_size
        with ctx.path.open("rb") as f:
            done = request(
                "POST",
                url,
                content=f,
                timeout=900,
                headers={
                    "Authorization": "OAuth " + token,
                    "offset": "0",
                    "file_size": str(size),
                    "Content-Length": str(size),
                    "Content-Type": "application/octet-stream",
                },
            ).json()
        if not done.get("success"):
            raise Retry("Meta no confirmó la carga completa.")

    def publish(self, ctx):
        self.profile(ctx)  # Comprueba la identidad justo antes de enviar.
        if ctx.account["network"] == "Facebook":
            return self._facebook(ctx)
        return self._instagram(ctx)

    def _facebook(self, ctx):
        token, resource = ctx.token["access"], f"{ctx.account['remote']}/video_reels"
        init = post(resource, token, upload_phase="start")
        video = init["video_id"]
        ctx.checkpoint("upload", video=video)
        self._send_file(ctx, checked_upload(init["upload_url"], UPLOAD))
        ctx.checkpoint("commit", video=video)
        result = post(
            resource,
            token,
            upload_phase="finish",
            video_id=video,
            video_state="PUBLISHED",
            description=ctx.text,
        )
        if not result.get("success"):
            raise Uncertain("Facebook no confirmó el envío del reel.")
        return Result(
            "processing", "Facebook aceptó el reel y lo está procesando.", video
        )

    def _instagram(self, ctx):
        token, remote = ctx.token["access"], ctx.account["remote"]
        extra = {}
        if ctx.options.get("cover") is not None:
            extra["thumb_offset"] = int(ctx.options["cover"] * 1000)
        init = post(
            f"{remote}/media",
            token,
            media_type="REELS",
            upload_type="resumable",
            caption=ctx.text,
            share_to_feed="true" if ctx.options.get("share_to_feed", True) else "false",
            **extra,
        )
        container = init["id"]
        ctx.checkpoint("upload", container=container)
        self._send_file(ctx, checked_upload(init["uri"], UPLOAD))
        for _ in range(60):
            state = graph(container, token, "status_code,status")
            if state["status_code"] == "FINISHED":
                break
            if state["status_code"] != "IN_PROGRESS":
                raise Rejected(
                    f"Instagram rechazó el video: {state.get('status') or state['status_code']}"
                )
            time.sleep(POLL)
        else:
            raise Retry("Instagram sigue procesando el video.", 120)
        ctx.checkpoint("commit", container=container)
        media = post(f"{remote}/media_publish", token, creation_id=container)["id"]
        return self._instagram_done(token, media)

    @staticmethod
    def _instagram_done(token, media):
        try:
            link = graph(media, token, "permalink").get("permalink", "")
        except (Rejected, Retry, Uncertain):
            link = ""
        return Result("sent", "Publicado en Instagram.", media, link)

    def reconcile(self, ctx, refs):
        token = ctx.token["access"]
        if refs.get("video"):
            data = graph(refs["video"], token, "status,permalink_url")
            state = data.get("status", {})
            phase = state.get("publishing_phase", {})
            if phase.get("status") == "complete":
                link = data.get("permalink_url", "")
                if link.startswith("/"):
                    link = "https://www.facebook.com" + link
                return Result("sent", "Publicado en Facebook.", refs["video"], link)
            failed = [
                state.get(k, {})
                for k in ("uploading_phase", "processing_phase", "publishing_phase")
                if state.get(k, {}).get("status") == "error"
            ]
            if failed or state.get("video_status") in (
                "error",
                "upload_failed",
                "expired",
            ):
                reason = next(
                    (
                        (f.get("error") or (f.get("errors") or [{}])[0]).get("message")
                        for f in failed
                    ),
                    "",
                )
                return Result(
                    "not_published",
                    "Facebook no pudo procesar el reel. " + (reason or ""),
                )
            if (
                state.get("uploading_phase", {}).get("status") == "complete"
                and phase.get("status") == "not_started"
                and state.get("processing_phase", {}).get("status") == "complete"
            ):
                return Result(
                    "not_published",
                    "Facebook recibió el archivo, pero no llegó la orden de publicar.",
                )
            return Result(
                "processing", "Facebook sigue procesando el reel.", refs["video"]
            )
        if refs.get("container"):
            state = graph(refs["container"], token, "status_code")["status_code"]
            if state == "PUBLISHED":
                recent = graph(
                    f"{ctx.account['remote']}/media",
                    token,
                    "id,caption,permalink",
                    limit=10,
                )["data"]
                match = next(
                    (
                        m
                        for m in recent
                        if (m.get("caption") or "").strip() == ctx.text.strip()
                    ),
                    None,
                )
                return Result(
                    "sent",
                    "Publicado en Instagram.",
                    match["id"] if match else "",
                    match["permalink"] if match else "",
                )
            if state in ("FINISHED", "ERROR", "EXPIRED"):
                return Result(
                    "not_published", "Instagram confirma que no se publicó."
                )
            return Result("processing", "Instagram sigue procesando el video.")
        return Result("unknown", "No hay referencia del envío para comprobarlo.")

    # --------------------------------------------------------------- métricas

    def metrics(self, ctx, provider_id):
        token = ctx.token["access"]
        if ctx.account["network"] == "Instagram":
            base = graph(provider_id, token, "like_count,comments_count")
            data = {
                "likes": base.get("like_count"),
                "comments": base.get("comments_count"),
            }
            if "instagram_manage_insights" in ctx.account["scopes"]:
                info = graph(
                    f"{provider_id}/insights",
                    token,
                    metric="views,reach,shares,saved,ig_reels_avg_watch_time",
                )["data"]
                values = {m["name"]: m["values"][0]["value"] for m in info}
                data.update(
                    views=values.get("views"),
                    reach=values.get("reach"),
                    shares=values.get("shares"),
                    saves=values.get("saved"),
                )
                if values.get("ig_reels_avg_watch_time") is not None:
                    data["avg_watch"] = values["ig_reels_avg_watch_time"] / 1000
            return data
        base = graph(
            provider_id,
            token,
            "views,likes.limit(0).summary(true),comments.limit(0).summary(true)",
        )
        return {
            "views": base.get("views"),
            "likes": base.get("likes", {}).get("summary", {}).get("total_count"),
            "comments": base.get("comments", {}).get("summary", {}).get("total_count"),
        }
