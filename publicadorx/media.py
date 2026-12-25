"""Biblioteca multimedia: ingesta validada, fotogramas, miniaturas, conversiones y subtítulos."""

import hashlib
import json
import math
import re
import subprocess
import time
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

from .config import settings
from .db import db, one, rows

# Solo contenedores de archivo: excluye listas HLS y concat, que podrían leer otras rutas.
FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpegts,mpeg,flv"
VIDEO_EXT = {
    ".mp4",
    ".mov",
    ".m4v",
    ".webm",
    ".mkv",
    ".avi",
    ".ts",
    ".mpg",
    ".mpeg",
    ".flv",
    ".3gp",
}
IMAGE_EXT = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
SAFE = ["-protocol_whitelist", "file"]


def text(value, limit, field="Este campo", empty=False):
    value = (value or "").strip()
    if (not value and not empty) or len(value) > limit:
        raise HTTPException(
            422,
            f"{field}: escribe entre 1 y {limit} caracteres."
            if not empty
            else f"{field}: máximo {limit} caracteres.",
        )
    return value


def file_hash(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def run(args, timeout, **kw):
    return subprocess.run(
        [str(a) for a in args],
        check=True,
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **kw,
    )


def probe(path):
    data = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                *SAFE,
                "-format_whitelist",
                FORMATS,
                "-show_entries",
                "format=duration,format_name,bit_rate:stream=codec_type,codec_name,width,height,avg_frame_rate,pix_fmt:stream_side_data=rotation:stream_disposition=attached_pic",
                "-of",
                "json",
                path,
            ],
            30,
        ).stdout
    )
    video = next(
        s
        for s in data["streams"]
        if s["codec_type"] == "video"
        and not s.get("disposition", {}).get("attached_pic")
    )
    audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    duration = float(data["format"]["duration"])
    width, height = video["width"], video["height"]
    if not (
        math.isfinite(duration)
        and duration > 0
        and 0 < width * height <= 8192 * 4320
        and width > 1
        and height > 1
    ):
        raise ValueError("medidas inválidas")
    if any(
        abs(int(d.get("rotation", 0))) % 180 == 90
        for d in video.get("side_data_list", [])
    ):
        width, height = height, width
    top, _, bottom = video.get("avg_frame_rate", "0/1").partition("/")
    return {
        "duration": duration,
        "width": width,
        "height": height,
        "info": {
            "vcodec": video["codec_name"],
            "acodec": audio["codec_name"] if audio else None,
            "container": "mp4"
            if "mp4" in data["format"]["format_name"]
            else data["format"]["format_name"].split(",")[0],
            "fps": round(int(top) / int(bottom or 1), 2) if int(bottom or 1) else 0,
            "pix_fmt": video.get("pix_fmt"),
            "bitrate": int(data["format"].get("bit_rate") or 0),
        },
    }


def store(brand, name, path, kind="video", parent=None, recipe=None, folder=""):
    """Registra un archivo ya colocado en la biblioteca del sistema."""
    if kind == "video":
        meta = probe(path)
        if meta["info"]["container"] == "mp4" and path.suffix == ".mov":
            meta["info"]["container"] = "mov"
    else:
        meta = image_probe(path)
    with db(write=True) as c:
        one(c, "SELECT id FROM brands WHERE id=?", brand)
        c.execute(
            """INSERT INTO videos(id,brand,name,duration,width,height,kind,path,sha256,size,info,parent,recipe,folder,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                path.stem,
                brand,
                text(name, 200, "Nombre"),
                meta["duration"],
                meta["width"],
                meta["height"],
                kind,
                path.relative_to(settings.root).as_posix(),
                file_hash(path),
                path.stat().st_size,
                json.dumps(meta["info"]),
                parent,
                recipe,
                folder,
                time.time(),
            ),
        )
    return path.stem


def image_probe(path):
    demuxer = "png_pipe" if path.suffix == ".png" else "jpeg_pipe"
    data = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                *SAFE,
                "-f",
                demuxer,
                "-show_entries",
                "stream=codec_name,width,height",
                "-of",
                "json",
                path,
            ],
            15,
        ).stdout
    )
    s = data["streams"][0]
    if (
        s["codec_name"] not in ("png", "mjpeg")
        or not 0 < s["width"] * s["height"] <= 8192 * 8192
    ):
        raise ValueError("imagen inválida")
    return {
        "duration": 0,
        "width": s["width"],
        "height": s["height"],
        "info": {"container": path.suffix[1:]},
    }


def new_path(brand, ext):
    directory = settings.root / "media" / str(brand)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory / (uuid4().hex + ext)


def ingest(brand, name, stream, folder=""):
    with db() as c:
        one(c, "SELECT id FROM brands WHERE id=?", brand)
    ext = Path(name or "").suffix.lower()
    if ext in IMAGE_EXT:
        kind, ext = "image", ".png" if ext == ".png" else ".jpg"
    elif ext in VIDEO_EXT or not ext:
        kind, ext = "video", ext or ".mp4"
    else:
        raise HTTPException(
            422, "Formato no admitido. Usa MP4, MOV, WebM, MKV, AVI, JPG o PNG."
        )
    dest = new_path(brand, ext)
    try:
        with dest.open("xb") as f:
            while chunk := stream.read(1024**2):
                if f.tell() + len(chunk) > settings.max_upload:
                    raise HTTPException(
                        413, f"Máximo {settings.max_upload // 1024**2} MiB por archivo."
                    )
                f.write(chunk)
        return store(brand, name or "Video", dest, kind, folder=folder)
    except Exception as e:
        dest.unlink(missing_ok=True)
        if isinstance(
            e,
            (
                ValueError,
                KeyError,
                IndexError,
                StopIteration,
                subprocess.SubprocessError,
            ),
        ):
            raise HTTPException(
                422, "El archivo no contiene un video o imagen válidos."
            ) from e
        raise


def get(brand, video, c=None):
    if c is None:
        with db() as con:
            return get(brand, video, con)
    v = one(c, "SELECT * FROM videos WHERE brand=? AND id=?", brand, video)
    v["info"], v["tags"] = json.loads(v["info"]), json.loads(v["tags"])
    return v


def path_of(brand, video):
    path = settings.root / get(brand, video)["path"]
    if not path.is_file():
        raise HTTPException(410, "El archivo original ya no está en el disco.")
    return path


def frame(brand, video, second, width=480):
    path = path_of(brand, video)
    try:
        jpg = run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-threads",
                "2",
                *SAFE,
                "-ss",
                second,
                "-i",
                path,
                "-frames:v",
                "1",
                "-vf",
                f"scale={width}:{width}:force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "-q:v",
                "4",
                "-",
            ],
            30,
        ).stdout
        if jpg:
            return jpg
    except subprocess.SubprocessError:
        pass
    raise HTTPException(422, "No se pudo extraer ese fotograma.")


def thumbnail(brand, video):
    media = get(brand, video)
    if media["kind"] == "image":
        return settings.root / media["path"]
    cache = settings.root / "cache" / str(brand)
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = cache / f"{video}.jpg"
    if not path.exists():
        temporary = cache / f"{video}-{uuid4().hex}.tmp"
        temporary.write_bytes(frame(brand, video, min(0.5, media["duration"] / 2)))
        temporary.replace(path)
    return path


def organize(brand, video, name=None, folder=None, tags=None):
    with db(write=True) as c:
        v = get(brand, video, c)
        c.execute(
            "UPDATE videos SET name=?,folder=?,tags=? WHERE id=?",
            (
                text(name, 200, "Nombre") if name is not None else v["name"],
                text(folder, 80, "Carpeta", empty=True)
                if folder is not None
                else v["folder"],
                json.dumps(
                    sorted(
                        {
                            t.strip().lower()[:40]
                            for t in (tags if tags is not None else v["tags"])
                            if t.strip()
                        }
                    ),
                    ensure_ascii=False,
                ),
                video,
            ),
        )


def delete(brand, video):
    """Solo elimina material sin historial de publicación."""
    with db(write=True) as c:
        v = get(brand, video, c)
        if c.execute(
            "SELECT 1 FROM posts WHERE video=? AND status NOT IN ('draft','review')",
            (video,),
        ).fetchone():
            raise HTTPException(
                409,
                "Este archivo tiene versiones aprobadas o publicadas y se conserva en el historial.",
            )
        if c.execute("SELECT 1 FROM videos WHERE parent=?", (video,)).fetchone():
            raise HTTPException(
                409, "Es el original de otra versión. Elimina antes la versión editada."
            )
        c.execute(
            "DELETE FROM post_versions WHERE post IN (SELECT id FROM posts WHERE video=?)",
            (video,),
        )
        c.execute("DELETE FROM posts WHERE video=?", (video,))
        c.execute("DELETE FROM proposals WHERE video=?", (video,))
        c.execute("DELETE FROM videos WHERE id=?", (video,))
        path = v["path"]
    (settings.root / path).unlink(missing_ok=True)
    (settings.root / "cache" / str(brand) / f"{video}.jpg").unlink(missing_ok=True)


# ---------------------------------------------------------------- preparación

RECIPES = {
    "networks": "Optimizado para todas las redes",
    "compatible": "MP4 H.264 + AAC",
    "vertical_blur": "Vertical 1080 × 1920 con fondo difuminado",
    "vertical_crop": "Vertical 1080 × 1920 recortado al centro",
    "square": "Cuadrado 1080 × 1080",
    "compress": "Comprimido (máximo 1080p)",
    "loudness": "Volumen normalizado a −14 LUFS",
    "subtitles": "Subtítulos incrustados",
}


VERTICAL = (
    "split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:4[bg];"
    "[b]scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2"
)


def srt_time(seconds):
    ms = max(0, round(seconds * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def to_srt(segments, width=38):
    """Convierte segmentos en subtítulos cortos; usa tiempos por palabra si existen."""
    cues = []
    for s in segments:
        words = s.get("words") or []
        if not words:
            tokens = s["text"].split()
            step = (s["end"] - s["start"]) / max(1, len(tokens))
            words = [
                {
                    "word": w,
                    "start": s["start"] + i * step,
                    "end": s["start"] + (i + 1) * step,
                }
                for i, w in enumerate(tokens)
            ]
        line = []
        for w in words:
            if line and len(" ".join(x["word"].strip() for x in [*line, w])) > width:
                cues.append(line)
                line = []
            line.append(w)
        if line:
            cues.append(line)
    return "\n".join(
        f"{i}\n{srt_time(c[0]['start'])} --> {srt_time(c[-1]['end'])}\n{' '.join(w['word'].strip() for w in c)}\n"
        for i, c in enumerate(cues, 1)
    )


def network_changes(m, loudness=None):
    """Qué le falta a un archivo para servir en todas las redes: (filtros de video, normalizar volumen).

    Un solo archivo vertical 1080 × 1920 en MP4 H.264 + AAC cumple los requisitos de todas.
    """
    width, height, info = m["width"], m["height"], m["info"]
    ratio, filters = width / height, []
    # Los videos largos horizontales conservan su formato: no son reels.
    if m["duration"] <= 180 and not 0.56 <= ratio <= 0.7:
        filters.append("vertical")
    elif min(width, height) > 1080:
        filters.append("scale")
    if (
        info.get("container") != "mp4"
        or info.get("vcodec") != "h264"
        or info.get("acodec") not in (None, "aac")
        or info.get("fps", 0) > 60
    ):
        filters.append("format")
    # Por debajo de -50 LUFS es silencio o ruido: subirlo lo empeora.
    quiet = loudness is not None and loudness > -50 and abs(loudness + 14) > 2
    return filters, quiet


def render(brand, video, recipe, srt=None, progress=lambda p: None, loudness=None):
    if recipe not in RECIPES:
        raise HTTPException(422, "Preparación desconocida.")
    media = get(brand, video)
    if media["kind"] != "video":
        raise HTTPException(422, "Elige un video.")
    source, dest = path_of(brand, video), new_path(brand, ".mp4")
    fit = "scale=trunc(iw/2)*2:trunc(ih/2)*2"
    filters = {
        "vertical_blur": VERTICAL,
        "vertical_crop": "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
        "square": "scale=1080:1080:force_original_aspect_ratio=increase,crop=1080:1080",
        "compress": "scale='if(gt(iw,ih),min(1920,iw),min(1080,iw))':-2",
    }.get(recipe, fit)
    normalize = recipe == "loudness"
    if recipe == "networks":
        changes, normalize = network_changes(media, loudness)
        if "vertical" in changes:
            filters = VERTICAL
        elif "scale" in changes:
            filters = "scale='if(gt(iw,ih),-2,1080)':'if(gt(iw,ih),1080,-2)'"
    subtitle = dest.with_suffix(".srt")
    if recipe == "subtitles":
        if not srt:
            raise HTTPException(
                422, "Transcribe el video antes de incrustar subtítulos."
            )
        subtitle.write_text(srt, encoding="utf-8")
        # El nombre es hexadecimal y ffmpeg se ejecuta en su carpeta: evita escapar rutas de Windows.
        filters = (
            f"subtitles={subtitle.name}:force_style='FontName=Arial,FontSize=13,Bold=1,PrimaryColour=&H00FFFFFF,"
            f"OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV=60',{fit}"
        )
    args = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-nostats",
        "-progress",
        "pipe:1",
        *SAFE,
        "-i",
        source,
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-vf",
        filters + ",setsar=1,format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "24" if recipe == "compress" else "19",
        "-maxrate",
        "8M" if recipe == "compress" else "18M",
        "-bufsize",
        "24M",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
        "-map_metadata",
        "-1",
    ]
    if normalize and media["info"].get("acodec"):
        args += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]
    if media["info"].get("fps", 0) > 60:
        args += ["-r", "60"]
    try:
        with subprocess.Popen(
            [str(a) for a in [*args, dest]],
            cwd=dest.parent,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        ) as p:
            for line in p.stdout:
                if m := re.match(r"out_time_us=(\d+)", line):
                    progress(min(0.99, int(m[1]) / 1e6 / media["duration"]))
        if p.returncode:
            raise ValueError("FFmpeg no pudo preparar esta versión.")
        base = re.sub(r"\.[A-Za-z0-9]{2,4}$", "", media["name"])[:150]
        return store(
            brand,
            f"{base} · {RECIPES[recipe]}"[:200],
            dest,
            parent=media["parent"] or video,
            recipe=recipe,
            folder=media["folder"],
        )
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    finally:
        subtitle.unlink(missing_ok=True)


def library(brand):
    with db() as c:
        one(c, "SELECT id FROM brands WHERE id=?", brand)
        items = rows(
            c,
            """SELECT v.id,v.name,v.kind,v.duration,v.width,v.height,v.size,v.info,v.parent,v.recipe,v.folder,v.tags,v.created_at,
            v.sha256, (SELECT group_concat(stage) FROM analyses a WHERE a.brand=v.brand AND a.sha256=v.sha256) AS stages
            FROM videos v WHERE v.brand=? ORDER BY v.rowid DESC""",
            brand,
        )
    for v in items:
        v["info"], v["tags"] = json.loads(v["info"]), json.loads(v["tags"])
        stages = (v.pop("stages") or "").split(",")
        v["analysis"] = [s for s in stages if s]
        v.pop("sha256")
    return items
