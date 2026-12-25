"""Reglas por red: límites, composición del texto, validación y guía de redacción."""

import re
import unicodedata

PLATFORMS = {
    "YouTube": {
        "provider": "youtube",
        "title": {"max": 100, "required": True, "label": "Título"},
        "text": {"max": 5000, "unit": "bytes"},
        "hashtags": 15,
        "ideal_hashtags": 3,
        "duration": [1, 43200],
        "short": 180,
        "daily": 50,
        "cover": True,
        "privacy": ["public", "unlisted", "private"],
        "guide": "YouTube Shorts. Título de 40 a 70 caracteres con la palabra clave al inicio, sin mayúsculas gritadas. "
        "Descripción de 2 a 4 frases que responda la intención de búsqueda, con la palabra clave natural en la primera línea y el enlace o llamada a la acción si existe. 3 a 5 hashtags. No usar los signos < ni >.",
    },
    "Instagram": {
        "provider": "meta",
        "title": {"max": 125, "required": False, "label": "Primera línea"},
        "text": {"max": 2200, "unit": "chars"},
        "hashtags": 30,
        "ideal_hashtags": 5,
        "duration": [3, 900],
        "daily": 25,
        "cover": True,
        "guide": "Instagram Reels. La primera línea (título) es el gancho y debe entenderse antes de «más», máximo 125 caracteres. "
        "Luego descripción natural en párrafos breves, una sola llamada a la acción (guardar, comentar, escribir por mensaje) y de 3 a 5 hashtags específicos. Los enlaces no son pulsables: no los incluyas.",
    },
    "Facebook": {
        "provider": "meta",
        "title": {"max": 125, "required": False, "label": "Primera línea"},
        "text": {"max": 5000, "unit": "chars"},
        "hashtags": 10,
        "ideal_hashtags": 2,
        "duration": [3, 90],
        "daily": 30,
        "guide": "Facebook Reels. Texto comprensible y cercano para público amplio, que invite a compartir o a responder una pregunta concreta. 2 a 4 frases. Máximo 3 hashtags.",
    },
    "TikTok": {
        "provider": "tiktok",
        "title": {"max": 100, "required": False, "label": "Gancho"},
        "text": {"max": 2200, "unit": "utf16"},
        "hashtags": 10,
        "ideal_hashtags": 4,
        "duration": [3, 600],
        "daily": 15,
        "cover": True,
        "guide": "TikTok. Texto corto y hablado, de 80 a 150 caracteres en total, con gancho inmediato y palabras que la gente buscaría en TikTok. 3 a 5 hashtags, sin #fyp ni #parati genéricos.",
    },
    "LinkedIn": {
        "provider": "linkedin",
        "title": {"max": 150, "required": False, "label": "Primera línea"},
        "text": {"max": 3000, "unit": "chars"},
        "hashtags": 10,
        "ideal_hashtags": 3,
        "duration": [3, 1800],
        "daily": 20,
        "guide": "LinkedIn. Tono profesional y educativo orientado a autoridad: una idea de apertura, 2 a 4 párrafos breves con el aprendizaje, cierre con pregunta o invitación comercial sobria. 3 hashtags.",
    },
    "X": {
        "provider": "x",
        "title": {"max": 100, "required": False, "label": "Apertura"},
        "text": {"max": 280, "unit": "x"},
        "hashtags": 3,
        "ideal_hashtags": 1,
        "duration": [0.5, 140],
        "daily": 50,
        "guide": "X. Todo el texto junto debe caber en 280 caracteres: una idea concisa con opinión o dato del video. Como mucho 1 o 2 hashtags.",
    },
    "Threads": {
        "provider": "threads",
        "title": {"max": 100, "required": False, "label": "Apertura"},
        "text": {"max": 500, "unit": "chars"},
        "hashtags": 1,
        "ideal_hashtags": 1,
        "duration": [1, 300],
        "daily": 100,
        "guide": "Threads. Conversacional y breve, menos de 500 caracteres, que invite a responder. Máximo un tema etiquetado.",
    },
}

HASHTAG = re.compile(r"[^\W_]\w*", re.UNICODE)


def clean_hashtags(value):
    """Acepta lista o texto. Devuelve «#uno #dos» sin repetidos."""
    items = value if isinstance(value, list) else re.split(r"[\s,]+", value or "")
    seen, result = set(), []
    for item in items:
        tag = str(item).strip().lstrip("#")
        if tag and HASHTAG.fullmatch(tag) and tag.lower() not in seen:
            seen.add(tag.lower())
            result.append("#" + tag)
    return " ".join(result)


def compose(network, title, description, hashtags):
    """Texto exacto que recibe la red. YouTube lleva el título en su propio campo."""
    parts = [description, hashtags]
    if network != "YouTube":
        parts.insert(0, title)
    return "\n\n".join(p for p in parts if p)


def measure(network, text):
    unit = PLATFORMS[network]["text"]["unit"]
    if unit == "bytes":
        return len(text.encode())
    if unit == "utf16":
        return len(text.encode("utf-16-le")) // 2
    if unit == "x":
        # Peso de X: los enlaces cuentan 23 y los caracteres fuera del rango latino cuentan 2.
        text, urls = re.subn(r"https?://\S+", "", unicodedata.normalize("NFC", text))
        weight = sum(
            1
            if ord(ch) <= 4351
            or 8192 <= ord(ch) <= 8205
            or 8208 <= ord(ch) <= 8223
            or 8242 <= ord(ch) <= 8247
            else 2
            for ch in text
        )
        return weight + 23 * urls
    return len(text)


def validate(network, title, description, hashtags, options, media, profile=None):
    """Errores que impiden aprobar y avisos que solo informan."""
    spec, issues = PLATFORMS[network], []

    def add(level, message):
        issues.append({"level": level, "message": message})

    text = compose(network, title, description, hashtags)
    size, limit = measure(network, text), spec["text"]["max"]
    if spec["title"]["required"] and not title:
        add("error", f"{network} necesita un título.")
    if not text and not title:
        add("error", "Escribe al menos una línea de texto.")
    if size > limit:
        add("error", f"El texto ocupa {size} de {limit} permitidos en {network}.")
    if len(title) > spec["title"]["max"]:
        add(
            "error" if network == "YouTube" else "warning",
            f"{spec['title']['label']}: {len(title)} de {spec['title']['max']} caracteres.",
        )
    if network == "YouTube" and re.search("[<>]", title + description):
        add("error", "YouTube no permite los signos < ni >.")
    tags = hashtags.split()
    if len(tags) > spec["hashtags"]:
        add(
            "error",
            f"{len(tags)} hashtags. El máximo para {network} es {spec['hashtags']}.",
        )
    if media["kind"] != "video":
        add("error", "Solo se pueden publicar videos.")
        return issues
    info = media["info"]
    if info.get("vcodec") != "h264" or info.get("container") != "mp4":
        add("error", "Convierte el video a MP4 H.264 antes de publicar.")
    if info.get("acodec") not in (None, "aac"):
        add(
            "warning",
            f"El audio es {info['acodec']}. AAC es el formato admitido por todas las redes.",
        )
    if not info.get("acodec"):
        add("warning", "El video no tiene audio.")
    low, high = spec["duration"]
    if options.get("max_duration"):
        high = min(high, options["max_duration"])
    if not low <= media["duration"] <= high:
        add(
            "error",
            f"Dura {media['duration']:.1f} s. {network} admite de {low} a {high} s por esta vía.",
        )
    ratio = media["width"] / media["height"]
    if network == "Facebook" and not 0.56 <= ratio <= 1.78:
        add(
            "error",
            "Facebook Reels admite proporciones entre 9:16 y 16:9. Usa «Adaptar a vertical».",
        )
    if ratio > 0.7 and network in ("Instagram", "TikTok", "Facebook"):
        add("warning", "No es vertical 9:16. Puedes adaptarlo en Preparación.")
    if network == "YouTube" and (ratio > 1 or media["duration"] > spec["short"]):
        add("warning", "Se publicará como video normal, no como Short.")
    if min(media["width"], media["height"]) < 540:
        add("warning", "Resolución baja. Se recomienda 1080 × 1920.")
    if (
        network == "TikTok"
        and options.get("mode") == "direct"
        and not options.get("privacy")
    ):
        add("error", "Elige quién puede ver el video en TikTok.")
    if (
        network == "TikTok"
        and options.get("branded_content")
        and options.get("privacy") == "SELF_ONLY"
    ):
        add("error", "TikTok no permite contenido de marca con visibilidad privada.")
    lowered = f"{title} {text}".lower()
    for word in (profile or {}).get("banned", []):
        if word and re.search(rf"(?<!\w){re.escape(word.lower())}(?!\w)", lowered):
            add("warning", f"Contiene una expresión vetada por la marca: «{word}».")
    return issues


NUMBER = re.compile(r"(?:[$€£]|S/\.?)?\s?\d+(?:[.,]\d+)*\s?(?:%|x\b)?")
CLAIMS = re.compile(
    r"(?<!\w)(garantizad[oa]s?|garantiza(?:mos)?|gratis|el mejor|la mejor|n[úu]mero uno|líder|100\s?%)(?!\w)",
    re.I,
)


def unsupported(text, evidence):
    """Cifras y superlativos del texto que no aparecen en el video ni en la marca."""

    def digits(value):
        return re.sub(r"[^\d]", "", value)

    known = {digits(n) for n in NUMBER.findall(evidence)}
    found = []
    for match in NUMBER.finditer(text):
        value = match.group().strip()
        if digits(value) and digits(value) not in known and value not in found:
            found.append(value)
    lowered = evidence.lower()
    for match in CLAIMS.finditer(text):
        if match.group().lower() not in lowered and match.group() not in found:
            found.append(match.group())
    return found
