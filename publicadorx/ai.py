"""Proveedores de IA intercambiables por sistema.

«anthropic» usa el SDK oficial. El resto usa el formato compatible con OpenAI, que también ofrecen
Gemini, Ollama, LM Studio, Groq u OpenRouter: así un modelo local no necesita código propio.
"""

import base64
import json
import re
import time

import httpx
from fastapi import HTTPException

from .db import db, one, rows
from .media import text
from .security import audit, seal, unseal

KINDS = {
    "anthropic": {"name": "Claude (Anthropic)", "base": "", "key": True},
    "openai": {"name": "OpenAI", "base": "https://api.openai.com/v1", "key": True},
    "gemini": {
        "name": "Gemini (Google)",
        "base": "https://generativelanguage.googleapis.com/v1beta/openai",
        "key": True,
    },
    "ollama": {
        "name": "Ollama (modelo local)",
        "base": "http://127.0.0.1:11434/v1",
        "key": False,
    },
    "compatible": {"name": "Compatible con OpenAI", "base": "", "key": False},
}
# Dólares por millón de tokens (entrada, salida). Solo precios publicados que conocemos.
PRICES = {
    "claude-opus-5-6": (4, 20),
    "claude-opus-5-5": (4, 20),
    "claude-sonnet-5-6": (2, 10),
    "claude-haiku-5-5": (0.10, 0.50),
}
DEFAULT_MODEL = "claude-opus-5-6"
FALLBACKS = {"claude-opus-5-6", "claude-opus-5-5", "claude-sonnet-5-6"}


class AIError(ValueError):
    pass


def save_provider(brand, kind, name="", base_url="", key="", model="", provider=None):
    if kind not in KINDS:
        raise HTTPException(422, "Proveedor de IA desconocido.")
    spec = KINDS[kind]
    base = (base_url or spec["base"]).strip().rstrip("/")
    if kind != "anthropic" and not re.match(r"https?://[^\s/]+", base):
        raise HTTPException(422, "Indica la dirección del servicio de IA.")
    model = text(
        model or (DEFAULT_MODEL if kind == "anthropic" else ""), 120, "Modelo"
    )
    with db(write=True) as c:
        one(c, "SELECT id FROM brands WHERE id=?", brand)
        old = (
            one(c, "SELECT * FROM ai_providers WHERE brand=? AND id=?", brand, provider)
            if provider
            else None
        )
        # Cambiar la dirección exige volver a escribir la clave: evita enviarla a otro servidor.
        keep = old and old["kind"] == kind and old["base_url"] == base
        if spec["key"] and not key and not keep:
            raise HTTPException(422, "Escribe la clave de API en este formulario.")
        secret = seal(key.strip()) if key else (old["secret"] if keep else None)
        values = (kind, text(name or spec["name"], 80, "Nombre"), base, secret, model)
        if old:
            c.execute(
                "UPDATE ai_providers SET kind=?,name=?,base_url=?,secret=?,model=? WHERE id=?",
                (*values, provider),
            )
        else:
            provider = c.execute(
                "INSERT INTO ai_providers(kind,name,base_url,secret,model,brand,created_at) VALUES(?,?,?,?,?,?,?)",
                (*values, brand, time.time()),
            ).lastrowid
        settings = json.loads(one(c, "SELECT ai FROM brands WHERE id=?", brand)["ai"])
        if not settings.get("text"):
            settings["text"] = provider
            c.execute(
                "UPDATE brands SET ai=? WHERE id=?", (json.dumps(settings), brand)
            )
        audit("owner", "ia.configurar", brand, kind, model, c=c)
    return provider


def delete_provider(brand, provider):
    with db(write=True) as c:
        one(
            c, "SELECT id FROM ai_providers WHERE brand=? AND id=?", brand, provider
        )
        c.execute("DELETE FROM ai_providers WHERE id=?", (provider,))
        settings = json.loads(one(c, "SELECT ai FROM brands WHERE id=?", brand)["ai"])
        if settings.get("text") == provider:
            settings.pop("text")
        if str(settings.get("transcriber", "")).startswith(f"provider:{provider}:"):
            settings["transcriber"] = "local:small"
        c.execute("UPDATE brands SET ai=? WHERE id=?", (json.dumps(settings), brand))
        audit("owner", "ia.eliminar", brand, provider, c=c)


def configure(brand, text_provider=None, transcriber=None, ocr=None, vision=None):
    with db(write=True) as c:
        settings = json.loads(one(c, "SELECT ai FROM brands WHERE id=?", brand)["ai"])
        if text_provider is not None:
            if text_provider:
                one(
                    c,
                    "SELECT id FROM ai_providers WHERE brand=? AND id=?",
                    brand,
                    text_provider,
                )
            settings["text"] = text_provider or None
        if transcriber is not None:
            m = re.fullmatch(
                r"off|local:(tiny|base|small|medium|large-v3|turbo)|provider:(\d+):([\w./-]{1,80})",
                transcriber,
            )
            if not m:
                raise HTTPException(422, "Transcriptor desconocido.")
            if m[2]:
                one(
                    c,
                    "SELECT id FROM ai_providers WHERE brand=? AND id=?",
                    brand,
                    int(m[2]),
                )
            settings["transcriber"] = transcriber
        if ocr is not None:
            settings["ocr"] = bool(ocr)
        if vision is not None:
            settings["vision"] = bool(vision)
        c.execute("UPDATE brands SET ai=? WHERE id=?", (json.dumps(settings), brand))


def overview(brand):
    with db() as c:
        settings = json.loads(one(c, "SELECT ai FROM brands WHERE id=?", brand)["ai"])
        providers = rows(
            c,
            "SELECT id,kind,name,base_url,model,secret IS NOT NULL AS has_key FROM ai_providers WHERE brand=? ORDER BY id",
            brand,
        )
        usage = rows(
            c,
            """SELECT model,task,count(*) AS calls,sum(input) AS input,sum(output) AS output,sum(cost) AS cost,
            sum(cost IS NULL) AS unpriced FROM ai_usage WHERE brand=? AND at>? GROUP BY model,task ORDER BY sum(output) DESC""",
            brand,
            time.time() - 30 * 86400,
        )
    return {
        "settings": {"transcriber": "local:small", "ocr": True, "vision": True}
        | settings,
        "providers": providers,
        "usage": usage,
        "kinds": KINDS,
        "prices": PRICES,
        "local": local_engines(),
    }


def local_engines():
    from importlib.util import find_spec

    return {
        "whisper": bool(find_spec("faster_whisper")),
        "ocr": bool(find_spec("rapidocr")),
    }


def provider_of(brand, provider=None):
    with db() as c:
        if provider is None:
            provider = json.loads(
                one(c, "SELECT ai FROM brands WHERE id=?", brand)["ai"]
            ).get("text")
        if not provider:
            return None
        row = c.execute(
            "SELECT * FROM ai_providers WHERE brand=? AND id=?", (brand, provider)
        ).fetchone()
    if not row:
        return None
    p = dict(row)
    p["key"] = unseal(p.pop("secret")) if p["secret"] else ""
    return p


def record(brand, p, task, used_in, used_out, model=None):
    model = model or p["model"]
    price = PRICES.get(model) if p["kind"] == "anthropic" else None
    if p["kind"] == "ollama":
        price = (0, 0)
    cost = (used_in * price[0] + used_out * price[1]) / 1e6 if price else None
    with db(write=True) as c:
        c.execute(
            "INSERT INTO ai_usage(brand,at,provider,model,task,input,output,cost) VALUES(?,?,?,?,?,?,?,?)",
            (brand, time.time(), p["name"], model, task, used_in, used_out, cost),
        )


def obj(**props):
    """Esquema JSON estricto, el subconjunto que aceptan todos los proveedores."""
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


def arr(items):
    return {"type": "array", "items": items}


STR = {"type": "string"}
NUM = {"type": "number"}


def conforms(value, schema):
    kind = schema["type"]
    if kind == "object":
        return isinstance(value, dict) and all(
            k in value and conforms(value[k], s)
            for k, s in schema["properties"].items()
        )
    if kind == "array":
        return isinstance(value, list) and all(
            conforms(v, schema["items"]) for v in value
        )
    if kind == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, str)


def complete(brand, task, system, prompt, schema, images=()):
    """Respuesta JSON validada. images: lista de (rótulo, JPEG)."""
    p = provider_of(brand)
    if not p:
        raise AIError(
            "Configura un proveedor en Inteligencia artificial o pide las propuestas a tu asistente por MCP."
        )
    call = _anthropic if p["kind"] == "anthropic" else _compatible
    raw = call(brand, p, task, system, prompt, schema, images)
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip()))
    except ValueError:
        data = None
    if data is None or not conforms(data, schema):
        raise AIError(
            f"{p['model']} no devolvió una respuesta válida. Vuelve a intentarlo o elige otro modelo."
        )
    return data, f"{p['name']} · {p['model']}"


def _anthropic(brand, p, task, system, prompt, schema, images):
    import anthropic

    content = []
    for label, jpg in images:
        content.append({"type": "text", "text": label})
        content.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": base64.b64encode(jpg).decode(),
                },
            }
        )
    content.append({"type": "text", "text": prompt})
    args = {
        "model": p["model"],
        "max_tokens": 16000,
        # La identidad de la marca se repite en cada llamada: se cachea.
        "system": [
            {
                "type": "text",
                "text": system,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        "messages": [{"role": "user", "content": content}],
        "output_config": {
            "effort": "medium",
            "format": {"type": "json_schema", "schema": schema},
        },
    }
    extra = {"base_url": p["base_url"]} if p["base_url"] else {}
    client = anthropic.Anthropic(api_key=p["key"], timeout=300, **extra)
    try:
        if p["model"] in FALLBACKS:
            # Si un filtro de seguridad rechaza la petición, la API la repite con otro modelo.
            response = client.beta.messages.create(
                **args, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
            )
        else:
            response = client.messages.create(**args)
    except anthropic.AuthenticationError:
        raise AIError("Anthropic rechazó la clave de API.") from None
    except anthropic.NotFoundError:
        raise AIError(f"El modelo {p['model']} no está disponible.") from None
    except anthropic.RateLimitError:
        raise AIError("Anthropic limitó las solicitudes. Espera un momento.") from None
    except anthropic.APIStatusError as e:
        raise AIError(f"Anthropic respondió {e.status_code}: {e.message[:200]}") from None
    except anthropic.APIConnectionError:
        raise AIError("No hay conexión con Anthropic.") from None
    u = response.usage
    used = (
        u.input_tokens
        + (u.cache_creation_input_tokens or 0)
        + (u.cache_read_input_tokens or 0)
    )
    record(brand, p, task, used, u.output_tokens, response.model)
    if response.stop_reason != "end_turn":
        raise AIError(f"Claude no completó la respuesta ({response.stop_reason}).")
    return next((b.text for b in response.content if b.type == "text"), "")


def _http(method, p, path, **kw):
    headers = {"Authorization": "Bearer " + p["key"]} if p["key"] else {}
    try:
        return httpx.request(
            method, p["base_url"] + path, headers=headers, timeout=300, **kw
        )
    except httpx.HTTPError as e:
        raise AIError(f"No hay conexión con {p['name']} ({type(e).__name__}).") from None


def _fail(p, response):
    try:
        data = response.json()
        data = data[0] if isinstance(data, list) else data
        error = data.get("error", data)
        detail = error.get("message", "") if isinstance(error, dict) else str(error)
    except (ValueError, AttributeError, IndexError):
        detail = ""
    raise AIError(f"{p['name']} respondió {response.status_code}. {detail[:200]}")


def _compatible(brand, p, task, system, prompt, schema, images):
    content = []
    for label, jpg in images:
        data = "data:image/jpeg;base64," + base64.b64encode(jpg).decode()
        content += [
            {"type": "text", "text": label},
            {"type": "image_url", "image_url": {"url": data}},
        ]
    content.append({"type": "text", "text": prompt})
    body = {
        "model": p["model"],
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": content if images else prompt},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "respuesta", "strict": True, "schema": schema},
        },
    }
    response = _http("POST", p, "/chat/completions", json=body)
    if response.status_code == 400:
        # Servidores locales sin esquemas estrictos: se pide JSON y se valida aquí.
        body["response_format"] = {"type": "json_object"}
        body["messages"][0]["content"] += (
            "\n\nResponde solo con un objeto JSON que cumpla este esquema:\n"
            + json.dumps(schema, ensure_ascii=False)
        )
        response = _http("POST", p, "/chat/completions", json=body)
    if response.status_code != 200:
        _fail(p, response)
    data = response.json()
    usage = data.get("usage") or {}
    record(
        brand,
        p,
        task,
        usage.get("prompt_tokens", 0),
        usage.get("completion_tokens", 0),
    )
    return data["choices"][0]["message"].get("content") or ""


def models(brand, provider):
    p = provider_of(brand, provider)
    if not p:
        raise HTTPException(404, "Proveedor no encontrado.")
    if p["kind"] == "anthropic":
        import anthropic

        try:
            return [
                m.id for m in anthropic.Anthropic(api_key=p["key"]).models.list()
            ]
        except anthropic.APIError as e:
            raise HTTPException(502, f"Anthropic: {e.message[:200]}") from None
    try:
        response = _http("GET", p, "/models")
        if response.status_code != 200:
            _fail(p, response)
    except AIError as e:
        raise HTTPException(502, str(e)) from None
    return sorted(
        m["id"].removeprefix("models/") for m in response.json().get("data", [])
    )


def transcribe_remote(brand, provider, model, audio, language):
    p = provider_of(brand, provider)
    if not p or p["kind"] == "anthropic":
        raise AIError("Ese proveedor no ofrece transcripción.")
    form = {"model": model}
    if language:
        form["language"] = language
    # Los tiempos por segmento solo existen en el formato verbose_json (whisper-1 y compatibles).
    timed = "whisper" in model
    form["response_format"] = "verbose_json" if timed else "json"
    with audio.open("rb") as f:
        response = _http(
            "POST",
            p,
            "/audio/transcriptions",
            data=form,
            files={"file": ("audio.mp3", f, "audio/mpeg")},
        )
    if response.status_code != 200:
        _fail(p, response)
    data = response.json()
    record(brand, p, "transcripción", 0, 0, model)
    segments = [
        {"start": s["start"], "end": s["end"], "text": s["text"].strip()}
        for s in data.get("segments") or []
    ]
    return {
        "language": data.get("language", language or ""),
        "text": data["text"].strip(),
        "segments": segments,
        "timed": bool(segments),
    }
