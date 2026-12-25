"""Conectores de Meta Business y TikTok para el estudio local."""

import hashlib
import time
from urllib.parse import urlencode, urlsplit

import httpx

VERSION = "v24.0"
GRAPH = f"https://graph.facebook.com/{VERSION}"
TIKTOK = "https://open.tiktokapis.com/v2"
SCOPES = {
    "meta": "pages_show_list,pages_read_engagement,pages_manage_posts,instagram_basic,instagram_content_publish",
    "tiktok": "user.info.basic,video.upload",
}
REDIRECT = {
    "meta": "http://localhost:8765/oauth/meta",
    "tiktok": "http://127.0.0.1:8765/oauth/tiktok",
}


def authorize(provider, client, nonce, verifier):
    params = {
        "state": nonce,
        "redirect_uri": REDIRECT[provider],
        "response_type": "code",
        "scope": SCOPES[provider],
    }
    if provider == "meta":
        params.update(client_id=client["key"])
        if client.get("config_id"):
            params.pop("scope")
            params["config_id"] = client["config_id"]
        return f"https://www.facebook.com/{VERSION}/dialog/oauth?" + urlencode(params)
    params.update(
        client_key=client["key"],
        code_challenge_method="S256",
        code_challenge=hashlib.sha256(verifier.encode()).hexdigest(),
    )
    return "https://www.tiktok.com/v2/auth/authorize/?" + urlencode(params)


def graph(resource, token, fields, **extra):
    return (
        httpx.get(
            f"{GRAPH}/{resource}",
            headers={"Authorization": "Bearer " + token},
            params={"fields": fields, **extra},
            timeout=25,
        )
        .raise_for_status()
        .json()
    )


def meta_options(client, code):
    params = {"client_id": client["key"], "client_secret": client["secret"]}

    def exchange(**args):
        return (
            httpx.get(
                GRAPH + "/oauth/access_token", params={**params, **args}, timeout=25
            )
            .raise_for_status()
            .json()["access_token"]
        )

    short = exchange(redirect_uri=REDIRECT["meta"], code=code)
    user = exchange(grant_type="fb_exchange_token", fb_exchange_token=short)
    pages = graph(
        "me/accounts",
        user,
        "id,name,access_token,instagram_business_account{id,username}",
        limit=100,
    )
    options = []
    for page in pages["data"]:
        ig = page.get("instagram_business_account")
        if not ig or not page.get("access_token"):
            continue
        options.append(
            [
                ("Facebook", page["name"], page["id"], page["access_token"]),
                ("Instagram", "@" + ig["username"], ig["id"], page["access_token"]),
            ]
        )
    return options


def tiktok_token(client, **params):
    data = (
        httpx.post(
            TIKTOK + "/oauth/token/",
            data={
                "client_key": client["key"],
                "client_secret": client["secret"],
                **params,
            },
            timeout=25,
        )
        .raise_for_status()
        .json()
    )
    if not set(SCOPES["tiktok"].split(",")).issubset(data["scope"].split(",")):
        raise ValueError("Faltan permisos de TikTok")
    return data


def tiktok_options(client, code, verifier):
    data = tiktok_token(
        client,
        grant_type="authorization_code",
        code=code,
        redirect_uri=REDIRECT["tiktok"],
        code_verifier=verifier,
    )
    info = (
        httpx.get(
            TIKTOK + "/user/info/",
            params={"fields": "open_id,display_name"},
            headers={"Authorization": "Bearer " + data["access_token"]},
            timeout=25,
        )
        .raise_for_status()
        .json()["data"]["user"]
    )
    if info["open_id"] != data["open_id"]:
        raise ValueError("Cuenta incorrecta")
    return [[("TikTok", info["display_name"], info["open_id"], data["refresh_token"])]]


def checked_upload(url, allowed):
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.hostname not in allowed
        or parts.port not in (None, 443)
        or parts.username is not None
    ):
        raise ValueError("Destino de carga desconocido")
    return url


def tiktok_inbox(token, path):
    # TikTok merges the remaining bytes into the last full chunk.
    size = path.stat().st_size
    chunk = min(size, 10 * 1024**2)
    count = size // chunk
    payload = {
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": size,
            "chunk_size": chunk,
            "total_chunk_count": count,
        }
    }
    data = (
        httpx.post(
            TIKTOK + "/post/publish/inbox/video/init/",
            json=payload,
            headers={"Authorization": "Bearer " + token},
            timeout=25,
        )
        .raise_for_status()
        .json()["data"]
    )
    url = checked_upload(
        data["upload_url"],
        {
            "open-upload.tiktokapis.com",
            "open-upload-us.tiktokapis.com",
            "open-upload-eu.tiktokapis.com",
        },
    )
    with path.open("rb") as f:
        for i in range(count):
            start = f.tell()
            block = f.read(chunk if i + 1 < count else size - start)
            httpx.put(
                url,
                content=block,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Range": f"bytes {start}-{f.tell() - 1}/{size}",
                },
                timeout=180,
            ).raise_for_status()
    return f"Carga aceptada · {data['publish_id']}. Abre la notificación de TikTok y añade el texto antes de publicar."


def verify_meta(network, token, remote):
    if network == "Facebook":
        actual = graph("me", token, "id")["id"]
    elif network == "Instagram":
        actual = graph("me", token, "instagram_business_account")[
            "instagram_business_account"
        ]["id"]
    else:
        raise ValueError("Red no admitida")
    if actual != remote:
        raise ValueError("Cambió la cuenta de Meta")


def meta_upload(network, token, remote, path, title, description):
    caption = title + "\n\n" + description

    def post(resource, **data):
        return (
            httpx.post(
                f"{GRAPH}/{resource}",
                headers={"Authorization": "Bearer " + token},
                data=data,
                timeout=45,
            )
            .raise_for_status()
            .json()
        )

    verify_meta(network, token, remote)
    if network == "Facebook":
        resource = f"{remote}/video_reels"
        init = post(resource, upload_phase="start")
        url = checked_upload(init["upload_url"], {"rupload.facebook.com"})
        video = init["video_id"]
    else:
        init = post(
            f"{remote}/media",
            media_type="REELS",
            upload_type="resumable",
            caption=caption,
        )
        video = init["id"]
        url = checked_upload(init["uri"], {"rupload.facebook.com"})
    size = str(path.stat().st_size)
    with path.open("rb") as f:
        uploaded = (
            httpx.post(
                url,
                content=f,
                headers={
                    "Authorization": "OAuth " + token,
                    "offset": "0",
                    "file_size": size,
                    "Content-Length": size,
                    "Content-Type": "application/octet-stream",
                },
                timeout=300,
            )
            .raise_for_status()
            .json()
        )
    if not uploaded.get("success"):
        raise ValueError("Carga incompleta")
    if network == "Facebook":
        result = post(
            resource,
            upload_phase="finish",
            video_id=video,
            video_state="PUBLISHED",
            description=caption,
        )
        if not result.get("success"):
            raise ValueError("Envío incompleto")
        return f"Reel enviado a Facebook · {video}"
    for _ in range(30):
        status = graph(video, token, "status_code")["status_code"]
        if status == "FINISHED":
            media = post(f"{remote}/media_publish", creation_id=video)
            return f"Reel enviado a Instagram · {media['id']}"
        if status != "IN_PROGRESS":
            break
        time.sleep(5)
    raise ValueError("No se confirmó el procesamiento de Instagram")
