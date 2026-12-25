"""LinkedIn: perfil personal con «Share on LinkedIn» y «Sign In with OpenID Connect»."""

import time
from urllib.parse import quote, urlencode

from .base import (
    Connector,
    Option,
    Reauthorize,
    Rejected,
    Result,
    Uncertain,
    bearer,
    checked_upload,
    request,
)

VERSION = "202610"
REST = "https://api.linkedin.com/rest"
SCOPES = "openid profile w_member_social"
HOSTS = {"www.linkedin.com", "api.linkedin.com", ".licdn.com", ".linkedin.com"}


def headers(access):
    return {
        **bearer(access),
        "LinkedIn-Version": VERSION,
        "X-Restli-Protocol-Version": "2.0.0",
    }


class LinkedIn(Connector):
    provider = "linkedin"
    networks = ("LinkedIn",)

    def authorize(self, client, state, verifier, redirect):
        return "https://www.linkedin.com/oauth/v2/authorization?" + urlencode(
            {
                "response_type": "code",
                "client_id": client["key"],
                "redirect_uri": redirect,
                "state": state,
                "scope": SCOPES,
            }
        )

    @staticmethod
    def _user(access):
        return request(
            "GET", "https://api.linkedin.com/v2/userinfo", headers=bearer(access)
        ).json()

    def _option(self, user, token, granted):
        return Option(
            "LinkedIn",
            user["name"],
            user["sub"],
            token,
            avatar_url=user.get("picture", ""),
            scopes=granted,
            expires_at=token.get("expires"),
        )

    def exchange(self, client, code, verifier, redirect):
        data = request(
            "POST",
            "https://www.linkedin.com/oauth/v2/accessToken",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect,
                "client_id": client["key"],
                "client_secret": client["secret"],
            },
        ).json()
        granted = data.get("scope", SCOPES).replace(",", " ").split()
        if "w_member_social" not in granted:
            raise Rejected("Falta el permiso w_member_social de LinkedIn.")
        token = {
            "access": data["access_token"],
            "expires": time.time() + float(data["expires_in"]),
        }
        return [[self._option(self._user(token["access"]), token, granted)]]

    def profile(self, ctx):
        if ctx.token.get("expires", 0) < time.time():
            raise Reauthorize("El permiso de LinkedIn caducó. Vuelve a vincular.")
        user = self._user(ctx.token["access"])
        if user["sub"] != ctx.account["remote"]:
            raise Reauthorize("El permiso corresponde ahora a otro perfil.")
        return self._option(user, ctx.token, ctx.account.get("scopes") or [])

    def publish(self, ctx):
        self.profile(ctx)
        access, size = ctx.token["access"], ctx.path.stat().st_size
        owner = "urn:li:person:" + ctx.account["remote"]
        init = request(
            "POST",
            REST + "/videos?action=initializeUpload",
            headers=headers(access),
            json={
                "initializeUploadRequest": {
                    "owner": owner,
                    "fileSizeBytes": size,
                    "uploadCaptions": False,
                    "uploadThumbnail": False,
                }
            },
        ).json()["value"]
        ctx.checkpoint("upload", video=init["video"])
        parts = []
        with ctx.path.open("rb") as f:
            for item in init["uploadInstructions"]:
                f.seek(item["firstByte"])
                sent = request(
                    "PUT",
                    checked_upload(item["uploadUrl"], HOSTS),
                    timeout=300,
                    content=f.read(item["lastByte"] - item["firstByte"] + 1),
                    headers={"Content-Type": "application/octet-stream"},
                )
                parts.append(sent.headers["etag"].strip('"'))
        request(
            "POST",
            REST + "/videos?action=finalizeUpload",
            headers=headers(access),
            json={
                "finalizeUploadRequest": {
                    "video": init["video"],
                    "uploadToken": init.get("uploadToken", ""),
                    "uploadedPartIds": parts,
                }
            },
        )
        for _ in range(60):
            state = request(
                "GET",
                f"{REST}/videos/{quote(init['video'], safe='')}",
                headers=headers(access),
            ).json()["status"]
            if state == "AVAILABLE":
                break
            if state == "PROCESSING_FAILED":
                raise Rejected("LinkedIn no pudo procesar el video.")
            time.sleep(5)
        ctx.checkpoint("commit", video=init["video"])
        response = request(
            "POST",
            REST + "/posts",
            headers=headers(access),
            json={
                "author": owner,
                "commentary": escape(ctx.text),
                "visibility": "PUBLIC",
                "distribution": {
                    "feedDistribution": "MAIN_FEED",
                    "targetEntities": [],
                    "thirdPartyDistributionChannels": [],
                },
                "content": {
                    "media": {"title": ctx.title or "Video", "id": init["video"]}
                },
                "lifecycleState": "PUBLISHED",
                "isReshareDisabledByAuthor": False,
            },
        )
        urn = response.headers.get("x-restli-id")
        if not urn:
            raise Uncertain("LinkedIn no devolvió el identificador de la publicación.")
        return Result(
            "sent",
            "Publicado en LinkedIn.",
            urn,
            "https://www.linkedin.com/feed/update/" + urn,
        )

    # Leer publicaciones propias exige r_member_social, restringido por LinkedIn:
    # un envío dudoso se comprueba a mano.


def escape(text):
    """Escapa los signos reservados del formato «little text», salvo los hashtags."""
    return "".join("\\" + ch if ch in r"\|{}@[]()<>*_~" else ch for ch in text)
