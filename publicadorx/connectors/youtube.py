"""YouTube con cliente OAuth de escritorio y carga reanudable.

Google pide clientes OAuth separados para uso interactivo y para agentes de IA. «youtube» lo usa el
propietario desde la web; «youtube_agent» solo se usa cuando el envío lo pidió un asistente por MCP.
"""

import base64
import hashlib
import json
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
    classify,
    request,
)

TOKEN = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOADS = "https://www.googleapis.com/upload/youtube/v3"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
HOSTS = {"www.googleapis.com", "youtube.googleapis.com"}
SCOPE = "https://www.googleapis.com/auth/"
BASE = ["youtube.upload", "youtube.readonly"]


def parse_client(raw):
    try:
        info = json.loads(raw)
        info = info.get("installed") or info["web"]
        client_id, secret = info["client_id"], info["client_secret"]
        if (
            isinstance(client_id, str)
            and client_id.endswith(".apps.googleusercontent.com")
            and isinstance(secret, str)
            and secret.strip()
        ):
            return {"client_id": client_id, "client_secret": secret}
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        pass
    raise ValueError("Selecciona el JSON de un cliente OAuth de Google.")


def scopes(client):
    return BASE + (["yt-analytics.readonly"] if client.get("metrics") else [])


class YouTube(Connector):
    provider = "youtube"
    networks = ("YouTube",)
    pkce = True

    def authorize(self, client, state, verifier, redirect):
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .decode()
            .rstrip("=")
        )
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
            {
                "client_id": client["client_id"],
                "response_type": "code",
                "redirect_uri": redirect,
                "scope": " ".join(SCOPE + s for s in scopes(client)),
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "access_type": "offline",
                "prompt": "consent select_account",
            }
        )

    @staticmethod
    def _token(client, **params):
        try:
            return request(
                "POST",
                TOKEN,
                data={
                    "client_id": client["client_id"],
                    "client_secret": client["client_secret"],
                    **params,
                },
            ).json()
        except Rejected as e:
            # invalid_grant: permiso retirado o caducado (7 días si la app está «En pruebas»).
            raise Reauthorize(f"Google pide volver a autorizar el canal. {e}") from None

    @staticmethod
    def _channel(access):
        items = (
            request(
                "GET",
                API + "/channels",
                headers=bearer(access),
                params={"part": "snippet,statistics", "mine": "true"},
            )
            .json()
            .get("items", [])
        )
        if len(items) != 1:
            raise Rejected("Esa cuenta de Google no tiene un canal de YouTube único.")
        return items[0]

    @staticmethod
    def _option(item, token, granted):
        s = item["snippet"]
        count = item.get("statistics", {}).get("subscriberCount")
        return Option(
            "YouTube",
            s["title"],
            item["id"],
            token,
            handle=s.get("customUrl", ""),
            avatar_url=s.get("thumbnails", {}).get("default", {}).get("url", ""),
            scopes=granted,
            followers=int(count) if count else None,
        )

    def exchange(self, client, code, verifier, redirect):
        data = self._token(
            client,
            grant_type="authorization_code",
            code=code,
            code_verifier=verifier,
            redirect_uri=redirect,
        )
        if "refresh_token" not in data:
            raise Rejected("Google no entregó un permiso duradero. Vuelve a autorizar.")
        granted = [
            s.removeprefix(SCOPE) for s in data.get("scope", "").split() if s
        ] or BASE
        if missing := [s for s in BASE if s not in granted]:
            raise Rejected("Faltan permisos de YouTube: " + ", ".join(missing))
        token = {
            "refresh": data["refresh_token"],
            "access": data["access_token"],
            "expires": time.time() + float(data.get("expires_in", 3600)),
        }
        return [[self._option(self._channel(data["access_token"]), token, granted)]]

    def access(self, ctx, force=False):
        t = ctx.token
        if not force and t.get("access") and t.get("expires", 0) > time.time() + 300:
            return t["access"]
        data = self._token(
            ctx.client, grant_type="refresh_token", refresh_token=t["refresh"]
        )
        ctx.token = {
            "refresh": data.get("refresh_token") or t["refresh"],
            "access": data["access_token"],
            "expires": time.time() + float(data.get("expires_in", 3600)),
        }
        ctx.save_token(ctx.token)
        return ctx.token["access"]

    def profile(self, ctx, force=True):
        item = self._channel(self.access(ctx, force))
        if item["id"] != ctx.account["remote"]:
            raise Reauthorize("El permiso corresponde ahora a otro canal.")
        return self._option(item, ctx.token, ctx.account.get("scopes") or [])

    def publish(self, ctx):
        self.profile(ctx, force=False)
        size, o = ctx.path.stat().st_size, ctx.options
        status = {
            "privacyStatus": o.get("privacy", "public"),
            "selfDeclaredMadeForKids": bool(o.get("made_for_kids")),
        }
        if o.get("ai_generated"):
            status["containsSyntheticMedia"] = True
        snippet = {"title": ctx.title, "description": ctx.text, "categoryId": "22"}
        if tags := [t.lstrip("#") for t in ctx.hashtags.split()]:
            snippet["tags"] = tags
        response = request(
            "POST",
            UPLOADS + "/videos",
            headers={
                **bearer(self.access(ctx)),
                "X-Upload-Content-Type": "video/mp4",
                "X-Upload-Content-Length": str(size),
            },
            params={
                "uploadType": "resumable",
                "part": "snippet,status",
                "notifySubscribers": "true" if o.get("notify", True) else "false",
            },
            json={"snippet": snippet, "status": status},
        )
        session = checked_upload(response.headers["location"], HOSTS)
        # La sesión permite preguntar a Google si el archivo llegó, sin volver a subirlo.
        ctx.checkpoint("commit", session=session, size=size)
        with ctx.path.open("rb") as f:
            data = self._send(ctx, session, f, 0, size)
        return self._uploaded(ctx, data)

    def _send(self, ctx, session, f, start, size):
        f.seek(start)
        headers = {
            "Content-Type": "video/mp4",
            "Content-Length": str(size - start),
        }
        if start:
            headers["Content-Range"] = f"bytes {start}-{size - 1}/{size}"
        return request("PUT", session, content=f, timeout=1800, headers=headers).json()

    def _uploaded(self, ctx, data):
        privacy = data.get("status", {}).get("privacyStatus", "")
        asked = ctx.options.get("privacy", "public")
        note = (
            f" Google lo dejó como «{privacy}», no «{asked}»: los proyectos sin auditar quedan en privado."
            if privacy and privacy != asked
            else ""
        )
        if ctx.cover and ctx.options.get("cover") is not None:
            try:
                request(
                    "POST",
                    UPLOADS + "/thumbnails/set",
                    headers={
                        **bearer(self.access(ctx)),
                        "Content-Type": "image/jpeg",
                    },
                    params={"videoId": data["id"]},
                    content=ctx.cover(),
                )
            except (Rejected, Retry, Uncertain):
                note += " No se pudo aplicar la portada (requiere un canal verificado)."
        return Result(
            "processing",
            "YouTube recibió el video." + note,
            data["id"],
            "https://youtu.be/" + data["id"],
        )

    def reconcile(self, ctx, refs):
        if refs.get("provider_id"):
            items = (
                request(
                    "GET",
                    API + "/videos",
                    headers=bearer(self.access(ctx)),
                    params={"part": "status", "id": refs["provider_id"]},
                )
                .json()
                .get("items", [])
            )
            link = "https://youtu.be/" + refs["provider_id"]
            if not items:
                return Result(
                    "unknown", "YouTube no devuelve el video. Compruébalo en Studio."
                )
            s = items[0]["status"]
            if s["uploadStatus"] in ("failed", "rejected", "deleted"):
                return Result(
                    "not_published",
                    f"YouTube lo rechazó: {s.get('failureReason') or s.get('rejectionReason') or s['uploadStatus']}",
                )
            if s["uploadStatus"] == "processed":
                asked = ctx.options.get("privacy", "public")
                note = (
                    ""
                    if s["privacyStatus"] == asked
                    else " Quedó en privado porque el proyecto de Google no está auditado."
                )
                return Result(
                    "sent",
                    f"Publicado en YouTube ({s['privacyStatus']}).{note}",
                    refs["provider_id"],
                    link,
                )
            return Result(
                "processing",
                "YouTube sigue procesando el video.",
                refs["provider_id"],
                link,
            )
        if not refs.get("session"):
            return Result("unknown", "No hay referencia del envío para comprobarlo.")
        session, size = checked_upload(refs["session"], HOSTS), refs["size"]
        response = request(
            "PUT",
            session,
            content=b"",
            headers={"Content-Range": f"bytes */{size}", "Content-Length": "0"},
            expect=(200, 201, 308, 404, 410),
        )
        if response.status_code in (404, 410):
            return Result(
                "unknown",
                "La sesión de carga caducó. Comprueba YouTube Studio antes de reintentar.",
            )
        if response.status_code == 308:
            # Google confirma cuántos bytes tiene: se continúa la misma carga, sin duplicar.
            received = response.headers.get("range", "")
            start = int(received.rsplit("-", 1)[1]) + 1 if "-" in received else 0
            with ctx.path.open("rb") as f:
                return self._uploaded(ctx, self._send(ctx, session, f, start, size))
        return self._uploaded(ctx, response.json())

    def metrics(self, ctx, provider_id):
        access = self.access(ctx)
        items = (
            request(
                "GET",
                API + "/videos",
                headers=bearer(access),
                params={"part": "statistics", "id": provider_id},
            )
            .json()
            .get("items", [])
        )
        if not items:
            return {}
        s = items[0]["statistics"]
        data = {
            "views": int(s.get("viewCount", 0)),
            "likes": int(s["likeCount"]) if "likeCount" in s else None,
            "comments": int(s["commentCount"]) if "commentCount" in s else None,
        }
        if "yt-analytics.readonly" in ctx.account["scopes"]:
            report = request(
                "GET",
                ANALYTICS,
                headers=bearer(access),
                params={
                    "ids": "channel==MINE",
                    "startDate": "2020-01-01",
                    "endDate": time.strftime("%Y-%m-%d"),
                    "metrics": "averageViewDuration,averageViewPercentage,shares",
                    "filters": "video==" + provider_id,
                },
            ).json()
            if report.get("rows"):
                watch, retention, shares = report["rows"][0]
                data.update(avg_watch=watch, retention=retention, shares=shares)
        return data

    def revoke(self, ctx):
        request(
            "POST",
            "https://oauth2.googleapis.com/revoke",
            data={"token": ctx.token["refresh"]},
        )


class YouTubeAgent(YouTube):
    """Mismo flujo con el cliente marcado para agentes de IA en Google Cloud."""

    provider = "youtube_agent"


__all__ = ["YouTube", "YouTubeAgent", "classify", "parse_client"]
