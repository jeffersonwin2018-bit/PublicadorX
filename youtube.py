"""OAuth for a local Google desktop client and single-request resumable upload."""

import base64
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlencode, urlparse

import httpx

TOKEN = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
REDIRECT = "http://127.0.0.1:8765/oauth/callback"


def parse_client(raw):
    try:
        info = json.loads(raw)["installed"]
        client_id = info["client_id"]
        secret = info["client_secret"]
        if (
            isinstance(client_id, str)
            and client_id.endswith(".apps.googleusercontent.com")
            and isinstance(secret, str)
            and secret.strip()
        ):
            return {"client_id": client_id, "client_secret": secret}
    except (ValueError, TypeError, KeyError, RecursionError):
        pass
    raise ValueError("Selecciona el JSON de un cliente OAuth de escritorio de Google.")


def credentials():
    path = os.getenv("PX_GOOGLE_CLIENT_FILE")
    if not path:
        return None
    return parse_client(Path(path).read_bytes())


def authorize(state, verifier, client):
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
        {
            "client_id": client["client_id"],
            "response_type": "code",
            "redirect_uri": REDIRECT,
            "scope": " ".join(
                "https://www.googleapis.com/auth/youtube." + s
                for s in ("upload", "readonly")
            ),
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent select_account",
        }
    )


def token(client, **params):
    return (
        httpx.post(TOKEN, data={**client, **params}, timeout=20)
        .raise_for_status()
        .json()
    )


def channel(access):
    channels = (
        httpx.get(
            API + "/channels",
            params={"part": "snippet", "mine": "true"},
            headers={"Authorization": "Bearer " + access},
            timeout=20,
        )
        .raise_for_status()
        .json()["items"]
    )
    if len(channels) != 1:
        raise ValueError("Selecciona un único canal.")
    return channels[0]["id"], channels[0]["snippet"]["title"]


def exchange(code, verifier, client):
    data = token(
        client,
        grant_type="authorization_code",
        code=code,
        code_verifier=verifier,
        redirect_uri=REDIRECT,
    )
    return *channel(data["access_token"]), data["refresh_token"]


def upload(refresh, expected, path, title, description, client=None):
    access = token(
        client or credentials(), grant_type="refresh_token", refresh_token=refresh
    )["access_token"]
    if channel(access)[0] != expected:
        raise ValueError("El canal cambió.")
    size = str(path.stat().st_size)
    response = httpx.post(
        "https://www.googleapis.com/upload/youtube/v3/videos",
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers={
            "Authorization": "Bearer " + access,
            "X-Upload-Content-Type": "video/mp4",
            "X-Upload-Content-Length": size,
        },
        json={
            "snippet": {"title": title, "description": description},
            "status": {"privacyStatus": "public"},
        },
        timeout=30,
    ).raise_for_status()
    location = response.headers["location"]
    url = urlparse(location)
    if url.scheme != "https" or url.hostname not in (
        "www.googleapis.com",
        "youtube.googleapis.com",
    ):
        raise ValueError("Destino de carga desconocido.")
    with path.open("rb") as f:
        data = (
            httpx.put(
                location,
                content=f,
                headers={"Content-Type": "video/mp4", "Content-Length": size},
                timeout=300,
            )
            .raise_for_status()
            .json()
        )
    return f"{data['id']} · {data['status']['privacyStatus']}"
