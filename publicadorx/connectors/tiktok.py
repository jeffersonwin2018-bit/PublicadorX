"""TikTok: Login Kit de escritorio (PKCE), carga a bandeja y Direct Post."""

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
    checked_upload,
    request,
)

API = "https://open.tiktokapis.com/v2"
UPLOAD = {
    "open-upload.tiktokapis.com",
    "open-upload-us.tiktokapis.com",
    "open-upload-eu.tiktokapis.com",
    "open-upload-i18n.tiktokapis.com",
}
CHUNK = 10 * 1024**2
BASE = ["user.info.basic", "video.upload"]


def scopes(client):
    return (
        BASE
        + (["video.publish"] if client.get("direct") else [])
        + (["video.list"] if client.get("metrics") else [])
    )


def call(path, token, body=None, method="POST", **params):
    """TikTok devuelve 200 con error.code distinto de «ok» en algunos fallos."""
    response = request(
        method,
        API + path,
        headers={**bearer(token), "Content-Type": "application/json; charset=UTF-8"},
        params=params or None,
        **({"json": body or {}} if method == "POST" else {}),
    ).json()
    error = response.get("error", {})
    if error.get("code", "ok") != "ok":
        if error["code"] == "access_token_invalid":
            raise Reauthorize("TikTok pide volver a autorizar la cuenta.")
        if error["code"] in ("rate_limit_exceeded",):
            raise Retry("TikTok limitó las solicitudes.", 300)
        raise Rejected(f"TikTok: {error.get('message') or error['code']}")
    return response["data"]


class TikTok(Connector):
    provider = "tiktok"
    networks = ("TikTok",)
    pkce = True

    def authorize(self, client, state, verifier, redirect):
        return "https://www.tiktok.com/v2/auth/authorize/?" + urlencode(
            {
                "client_key": client["key"],
                "scope": ",".join(scopes(client)),
                "response_type": "code",
                "redirect_uri": redirect,
                "state": state,
                # TikTok para escritorio exige el SHA-256 en hexadecimal, no en base64url.
                "code_challenge": hashlib.sha256(verifier.encode()).hexdigest(),
                "code_challenge_method": "S256",
            }
        )

    def _token(self, client, **params):
        data = request(
            "POST",
            API + "/oauth/token/",
            data={
                "client_key": client["key"],
                "client_secret": client["secret"],
                **params,
            },
        ).json()
        if "access_token" not in data:
            raise Reauthorize(
                "TikTok no renovó el acceso: "
                + str(
                    data.get("error_description")
                    or data.get("error")
                    or "respuesta vacía"
                )
            )
        return data

    @staticmethod
    def _pack(data):
        return {
            "refresh": data["refresh_token"],
            "access": data["access_token"],
            "expires": time.time() + float(data.get("expires_in", 86400)),
        }

    def exchange(self, client, code, verifier, redirect):
        data = self._token(
            client,
            grant_type="authorization_code",
            code=code,
            redirect_uri=redirect,
            code_verifier=verifier,
        )
        granted = data["scope"].split(",")
        missing = [s for s in BASE if s not in granted]
        if missing:
            raise Rejected("Faltan permisos de TikTok: " + ", ".join(missing))
        user = self._user(data["access_token"])
        if user["open_id"] != data["open_id"]:
            raise Rejected("TikTok devolvió otra cuenta.")
        return [[self._option(user, self._pack(data), granted, data)]]

    @staticmethod
    def _user(access):
        return call(
            "/user/info/",
            access,
            method="GET",
            fields="open_id,display_name,avatar_url",
        )["user"]

    @staticmethod
    def _option(user, token, granted, data=None):
        refresh = float((data or {}).get("refresh_expires_in") or 0)
        return Option(
            "TikTok",
            user["display_name"],
            user["open_id"],
            token,
            avatar_url=user.get("avatar_url", ""),
            scopes=granted,
            expires_at=time.time() + refresh if refresh else None,
        )

    def access(self, ctx, force=False):
        token = ctx.token
        if (
            not force
            and token.get("access")
            and token.get("expires", 0) > time.time() + 300
        ):
            return token["access"]
        data = self._token(
            ctx.client, grant_type="refresh_token", refresh_token=token["refresh"]
        )
        # No sustituye el permiso guardado si TikTok responde con otra identidad.
        if data["open_id"] != ctx.account["remote"]:
            raise Reauthorize("TikTok devolvió otra cuenta al renovar el acceso.")
        ctx.token = self._pack(data)
        ctx.save_token(ctx.token)
        return ctx.token["access"]

    def profile(self, ctx):
        access = self.access(ctx, force=True)
        user = self._user(access)
        if user["open_id"] != ctx.account["remote"]:
            raise Reauthorize("La cuenta de TikTok ya no coincide con la vinculada.")
        return self._option(user, ctx.token, ctx.account.get("scopes") or [])

    def creator(self, ctx):
        """Opciones que TikTok obliga a mostrar antes de una publicación directa."""
        return call("/post/publish/creator_info/query/", self.access(ctx))

    def publish(self, ctx):
        access = self.access(ctx)
        size = ctx.path.stat().st_size
        chunk = min(size, CHUNK)
        count = max(1, size // chunk)
        body = {
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": size,
                "chunk_size": chunk,
                "total_chunk_count": count,
            }
        }
        direct, o = ctx.options.get("mode") == "direct", ctx.options
        if direct:
            if "video.publish" not in ctx.account["scopes"]:
                raise Rejected(
                    "La cuenta no autorizó Direct Post (video.publish). Vuelve a vincularla con esa opción activa."
                )
            info = self.creator(ctx)
            if o.get("privacy") not in info["privacy_level_options"]:
                raise Rejected(
                    "TikTok ya no permite esa visibilidad en esta cuenta. Elige otra y aprueba de nuevo."
                )
            if ctx.duration > info.get("max_video_post_duration_sec", 600):
                raise Rejected(
                    "El video supera la duración que TikTok permite a esta cuenta."
                )
            body["post_info"] = {
                "title": ctx.text,
                "privacy_level": o["privacy"],
                "disable_comment": bool(o.get("disable_comment"))
                or info.get("comment_disabled", False),
                "disable_duet": bool(o.get("disable_duet"))
                or info.get("duet_disabled", False),
                "disable_stitch": bool(o.get("disable_stitch"))
                or info.get("stitch_disabled", False),
                "brand_organic_toggle": bool(o.get("own_brand")),
                "brand_content_toggle": bool(o.get("branded_content")),
                "is_aigc": bool(o.get("ai_generated")),
            }
            if o.get("cover") is not None:
                body["post_info"]["video_cover_timestamp_ms"] = int(o["cover"] * 1000)
        data = call(
            "/post/publish/video/init/"
            if direct
            else "/post/publish/inbox/video/init/",
            access,
            body,
        )
        url = checked_upload(data["upload_url"], UPLOAD)
        refs = {"publish_id": data["publish_id"], "direct": direct}
        ctx.checkpoint("upload", **refs)
        with ctx.path.open("rb") as f:
            for i in range(count):
                start = f.tell()
                # El último bloque absorbe el resto, como pide TikTok.
                block = f.read(chunk if i + 1 < count else size - start)
                if i + 1 == count:
                    ctx.checkpoint("commit", **refs)
                request(
                    "PUT",
                    url,
                    content=block,
                    timeout=300,
                    headers={
                        "Content-Type": "video/mp4",
                        "Content-Range": f"bytes {start}-{f.tell() - 1}/{size}",
                    },
                )
        return Result("processing", "TikTok recibió el video y lo está procesando.")

    def reconcile(self, ctx, refs):
        if not refs.get("publish_id"):
            return Result("unknown", "No hay referencia del envío para comprobarlo.")
        data = call(
            "/post/publish/status/fetch/",
            self.access(ctx),
            {"publish_id": refs["publish_id"]},
        )
        state = data["status"]
        # El nombre del campo lleva esa errata en la API de TikTok.
        ids = (
            data.get("publicaly_available_post_id")
            or data.get("publicly_available_post_id")
            or []
        )
        if state == "PUBLISH_COMPLETE":
            return Result(
                "sent",
                "Publicado en TikTok."
                if ids
                else "TikTok completó la publicación. El enlace aparece cuando es pública y pasa la moderación.",
                str(ids[0]) if ids else "",
                self._link(ctx, str(ids[0])) if ids else "",
            )
        if state == "SEND_TO_USER_INBOX":
            return Result(
                "inbox",
                "El video está en la bandeja de TikTok. Abre la notificación en la app, pega el texto y publícalo tú.",
            )
        if state == "FAILED":
            return Result(
                "not_published",
                f"TikTok lo rechazó: {data.get('fail_reason', 'sin detalle')}",
            )
        return Result("processing", "TikTok sigue procesando el video.")

    def _link(self, ctx, post):
        if "video.list" not in ctx.account["scopes"]:
            return ""
        videos = self._query(ctx, post)
        return videos[0].get("share_url", "") if videos else ""

    def _query(self, ctx, post):
        return call(
            "/video/query/",
            self.access(ctx),
            {"filters": {"video_ids": [post]}},
            fields="id,share_url,view_count,like_count,comment_count,share_count",
        )["videos"]

    def metrics(self, ctx, provider_id):
        if "video.list" not in ctx.account["scopes"]:
            raise Rejected("Falta el permiso video.list para leer métricas de TikTok.")
        videos = self._query(ctx, provider_id)
        if not videos:
            return {}
        v = videos[0]
        return {
            "views": v.get("view_count"),
            "likes": v.get("like_count"),
            "comments": v.get("comment_count"),
            "shares": v.get("share_count"),
        }

    def revoke(self, ctx):
        request(
            "POST",
            API + "/oauth/revoke/",
            data={
                "client_key": ctx.client["key"],
                "client_secret": ctx.client["secret"],
                "token": self.access(ctx),
            },
        )
