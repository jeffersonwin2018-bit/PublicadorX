"""Métricas reales y aprendizaje. Nunca estima un dato que la red no devolvió."""

import json
import statistics
import time
from collections import defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import analysis, systems
from .db import db, one, rows

FIELDS = (
    "views",
    "likes",
    "comments",
    "shares",
    "saves",
    "reach",
    "avg_watch",
    "retention",
)
MIN_GROUP = 3  # Con menos publicaciones por grupo no se saca ninguna conclusión.
DAYS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def collect(brand, post):
    with db() as c:
        p = one(
            c,
            "SELECT account,provider_id,status FROM posts WHERE brand=? AND id=?",
            brand,
            post,
        )
    if p["status"] != "sent" or not p["provider_id"]:
        raise ValueError(
            "Esta publicación no tiene un identificador para consultar métricas."
        )
    with systems.account_locks[p["account"]]:
        connector, ctx = systems.context(brand, p["account"])
        data = connector.metrics(ctx, p["provider_id"])
    data = {k: v for k, v in data.items() if k in FIELDS and v is not None}
    if not data:
        raise ValueError("La red todavía no ofrece métricas de esta publicación.")
    with db(write=True) as c:
        c.execute(
            f"INSERT INTO metrics(brand,post,at,raw,{','.join(data)}) VALUES(?,?,?,?{',?' * len(data)})",
            (brand, post, time.time(), json.dumps(data), *data.values()),
        )
    return data


def published(brand):
    """Última lectura de cada publicación, con los rasgos que se comparan."""
    zone = systems.get(brand)["profile"].get("timezone")
    tz = ZoneInfo(zone) if zone else None
    with db() as c:
        items = rows(
            c,
            f"""SELECT p.id,p.title,p.description,p.video,p.permalink,p.published_at,a.network,a.label,v.duration,
            v.sha256,m.at AS measured_at,{",".join("m." + f for f in FIELDS)} FROM posts p
            JOIN accounts a ON a.id=p.account JOIN videos v ON v.id=p.video
            LEFT JOIN metrics m ON m.id=(SELECT id FROM metrics WHERE post=p.id ORDER BY at DESC LIMIT 1)
            WHERE p.brand=? AND p.status='sent' ORDER BY p.published_at DESC""",
            brand,
        )
        notes = {}
        for r in rows(
            c,
            "SELECT video,data FROM proposals WHERE brand=?",
            brand,
        ):
            for o in json.loads(r["data"]):
                notes[r["video"], o["title"], o["description"]] = o
    for p in items:
        moment = datetime.fromtimestamp(p["published_at"] or 0, timezone.utc)
        moment = moment.astimezone(tz)
        p["weekday"], p["hour"] = DAYS[moment.weekday()], moment.hour
        note = notes.get((p["video"], p["title"], p["description"]), {})
        p["hook"], p["cta"] = note.get("hook"), note.get("cta")
        known = analysis.cached(brand, p.pop("sha256"), "comprension") or {}
        p["topic"] = known.get("tema")
        p["hook"] = p["hook"] or known.get("gancho", {}).get("tipo")
        actions = [p[k] for k in ("likes", "comments", "shares", "saves")]
        p["interaction"] = (
            round(100 * sum(a or 0 for a in actions) / p["views"], 2)
            if p["views"] and any(a is not None for a in actions)
            else None
        )
    return items


def band(duration):
    for limit, name in (
        (15, "hasta 15 s"),
        (30, "16 a 30 s"),
        (60, "31 a 60 s"),
        (90, "61 a 90 s"),
    ):
        if duration <= limit:
            return name
    return "más de 90 s"


def slot(hour):
    start = hour // 3 * 3
    return f"{start:02}:00 a {start + 3:02}:00"


DIMENSIONS = {
    "hour": ("Horario", lambda p: slot(p["hour"])),
    "weekday": ("Día", lambda p: p["weekday"]),
    "duration": ("Duración", lambda p: band(p["duration"])),
    "hook": ("Tipo de gancho", lambda p: (p["hook"] or "").lower() or None),
    "cta": (
        "Llamada a la acción",
        lambda p: None
        if p["cta"] is None
        else "con llamada"
        if p["cta"]
        else "sin llamada",
    ),
}


def compare(items):
    """Compara medianas dentro de cada red: 1000 vistas no significan lo mismo en todas."""
    result = []
    by_network = defaultdict(list)
    for p in items:
        # Una publicación con menos de un día todavía está creciendo y sesgaría la comparación.
        if p["views"] is not None and p["measured_at"] - p["published_at"] > 86400:
            by_network[p["network"]].append(p)
    for network, group in by_network.items():
        base = statistics.median(p["views"] for p in group)
        for key, (label, pick) in DIMENSIONS.items():
            groups = defaultdict(list)
            for p in group:
                if value := pick(p):
                    groups[value].append(p["views"])
            ranked = [
                {
                    "value": value,
                    "median_views": statistics.median(views),
                    "count": len(views),
                }
                for value, views in groups.items()
            ]
            solid = [g for g in ranked if g["count"] >= MIN_GROUP]
            if len(solid) < 2:
                continue
            solid.sort(key=lambda g: -g["median_views"])
            best = solid[0]
            result.append(
                {
                    "network": network,
                    "dimension": key,
                    "label": label,
                    "groups": solid,
                    "best": best["value"],
                    "lift": round(100 * (best["median_views"] / base - 1))
                    if base
                    else None,
                    "sample": sum(g["count"] for g in solid),
                }
            )
    return result


def lessons(brand):
    """Frases para el redactor. Solo diferencias reales y con muestra suficiente."""
    items = published(brand)
    lines = [
        f"- {c['network']}, {c['label'].lower()}: «{c['best']}» tuvo la mediana de vistas más alta ({c['lift']:+} % sobre la mediana, {c['sample']} publicaciones)."
        for c in compare(items)
        if c["lift"] and c["lift"] >= 15 and c["dimension"] in ("hook", "cta", "duration")
    ]
    best = sorted(
        (p for p in items if p["views"]), key=lambda p: -p["views"]
    )
    if len(best) >= 5:
        lines += [
            f"- Título con más vistas en {p['network']}: «{p['title'] or p['description'][:80]}» ({p['views']} vistas)."
            for p in best[:3]
        ]
    return lines


def summary(brand, days=90):
    since = time.time() - days * 86400
    items = [p for p in published(brand) if (p["published_at"] or 0) > since]
    measured = [p for p in items if p["measured_at"]]
    networks = {}
    for p in items:
        n = networks.setdefault(
            p["network"], {"posts": 0, "measured": 0, **dict.fromkeys(FIELDS[:6])}
        )
        n["posts"] += 1
        n["measured"] += bool(p["measured_at"])
        for f in FIELDS[:6]:
            if p[f] is not None:
                n[f] = (n[f] or 0) + p[f]
    totals = {
        f: sum(n[f] for n in networks.values() if n[f] is not None)
        if any(n[f] is not None for n in networks.values())
        else None
        for f in FIELDS[:6]
    }
    with db() as c:
        growth = rows(
            c,
            """SELECT date(m.at,'unixepoch') AS day,sum(m.views) AS views FROM metrics m WHERE m.brand=? AND m.at>? AND m.id IN
            (SELECT max(id) FROM metrics GROUP BY post,date(at,'unixepoch')) GROUP BY day ORDER BY day""",
            brand,
            since,
        )
    comparisons = compare(items)
    return {
        "posts": items,
        "measured": len(measured),
        "networks": networks,
        "totals": totals,
        "readings": growth,
        "comparisons": comparisons,
        "recommendations": recommend(comparisons, items),
        "minimum": MIN_GROUP,
    }


def recommend(comparisons, items):
    result = [
        {
            "text": f"{c['network']}: prueba más publicaciones con {c['label'].lower()} «{c['best']}».",
            "basis": f"Mediana {c['groups'][0]['median_views']:.0f} vistas frente a {c['groups'][-1]['median_views']:.0f} en «{c['groups'][-1]['value']}». {c['sample']} publicaciones. Indicio, no garantía.",
        }
        for c in comparisons
        if c["lift"] and c["lift"] >= 15
    ]
    if not result:
        count = sum(1 for p in items if p["views"] is not None)
        result.append(
            {
                "text": "Todavía no hay datos suficientes para recomendar.",
                "basis": f"{count} publicaciones medidas. Hacen falta al menos {MIN_GROUP} por grupo con más de un día publicadas.",
            }
        )
    return result
