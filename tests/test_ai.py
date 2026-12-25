"""Análisis, redacción e IA con proveedores simulados. Los cálculos de FFmpeg y OCR son reales."""

import json
import time
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi import HTTPException

from publicadorx import ai, analysis, copywriter, insights, jobs, media, platforms, posts, systems
from publicadorx.db import db

from .base import Case

COMPREHENSION = {
    "tema": "Automatización", "resumen": "r", "mensaje_principal": "m", "publico": "p", "tipo_contenido": "t",
    "tono": "t", "contexto_visual": "c", "productos_servicios": [], "palabras_clave": [], "hechos_verificables": [],
    "gancho": {"texto": "x", "tipo": "pregunta", "evaluacion": "e"}, "momentos": [], "mejoras": [],
}


def option(title, **kw):
    return {"titulo": title, "descripcion": "Texto", "hashtags": ["#Ia", "ia"], "gancho": "pregunta", "llamada_accion": "", "motivo": "m", **kw}


def chat(data):
    return {"choices": [{"message": {"content": json.dumps(data)}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}


class Intelligence(Case):
    def openai(self, brand=1):
        return ai.save_provider(brand, "openai", key="clave-openai", model="modelo")

    def test_technical_analysis_is_measured(self):
        vid = self.video()
        data = analysis.technical(media.path_of(1, vid), 4, True)
        self.assertEqual([s["start"] for s in data["scenes"]], [0, 1.5, 3.0])
        self.assertIsNotNone(data["loudness"])
        moments = analysis.key_moments(data["scenes"], 4)
        self.assertEqual(moments, sorted(moments))
        self.assertLessEqual(len(moments), 10)

    def test_analysis_without_provider_never_invents(self):
        vid = self.video()
        ai.configure(1, transcriber="off", ocr=False)
        r = analysis.analyze(1, vid)
        self.assertNotIn("comprension", r)
        self.assertTrue(r["avisos"]["problems"])
        with self.assertRaises(HTTPException) as e:
            copywriter.generate(1, vid)
        self.assertEqual(e.exception.status_code, 422)

    def test_pipeline_caches_and_creates_drafts(self):
        vid, provider = self.video(), self.openai()
        acc = self.account("Instagram")
        self.account("Facebook", "9")
        ai.configure(1, transcriber=f"provider:{provider}:whisper-1", ocr=False)
        speech = {"text": "Automatiza tu negocio en 3 pasos", "language": "es", "segments": [{"start": 0, "end": 2, "text": " Automatiza tu negocio en 3 pasos"}]}
        bad = option("Largo", descripcion="y" * 2300)
        fake = self.provider(
            ("POST", "/audio/transcriptions", speech),
            ("POST", "/chat/completions", [
                chat(COMPREHENSION),
                chat({"instagram": [bad, option("Automatiza en 3 pasos")], "facebook": [option("Gana 5000 soles")]}),
            ]),
        )
        job = jobs.enqueue(1, "analyze", vid, {"video": vid, "generate": True})
        self.advance()
        self.assertEqual(jobs.status(1, job)["state"], "done", jobs.status(1, job))
        first = fake.calls[1][2]["json"]
        self.assertEqual(first["response_format"]["type"], "json_schema")
        self.assertTrue(any(p["type"] == "image_url" for p in first["messages"][1]["content"]))
        options = copywriter.proposals(1, vid)
        self.assertEqual(options["Instagram"]["options"][1]["warnings"], [])
        self.assertIn("5000", options["Facebook"]["options"][0]["warnings"][0])
        items = {p["network"]: p for p in posts.listing(1)}
        self.assertEqual(items["Instagram"]["title"], "Automatiza en 3 pasos")
        self.assertEqual((items["Instagram"]["status"], items["Instagram"]["hashtags"]), ("review", "#Ia"))
        # Repetir el análisis no vuelve a pagar; regenerar no pisa el texto existente.
        analysis.analyze(1, vid)
        self.assertEqual(len(fake.calls), 3)
        self.assertEqual(sum(1 for _ in posts.listing(1)), 2)
        self.assertIn("Automatiza", self.client().get(f"/api/1/videos/{vid}/srt").text)
        # El otro sistema no comparte ni la caché.
        other = self.video(2)
        self.assertNotIn("transcripcion", analysis.report(2, other))
        usage = ai.overview(1)["usage"]
        self.assertEqual(sum(u["calls"] for u in usage), 3)
        self.assertEqual(acc, items["Instagram"]["account"])

    def test_compatible_provider_without_strict_schemas(self):
        ai.save_provider(1, "ollama", model="local")
        fake = self.provider(("POST", "11434/v1/chat/completions", [(400, {}), chat({"a": "b"})]))
        data, _ = ai.complete(1, "t", "s", "p", ai.obj(a=ai.STR))
        self.assertEqual(data, {"a": "b"})
        self.assertEqual(fake.calls[1][2]["json"]["response_format"], {"type": "json_object"})
        fake.routes[0] = ("POST", "/chat/completions", chat({"otro": 1}))
        with self.assertRaises(ai.AIError):
            ai.complete(1, "t", "s", "p", ai.obj(a=ai.STR))

    def test_anthropic_request(self):
        import anthropic

        ai.save_provider(1, "anthropic", key="clave-claude")
        reply = SimpleNamespace(
            usage=SimpleNamespace(input_tokens=1000, output_tokens=100, cache_creation_input_tokens=0, cache_read_input_tokens=0),
            model="claude-opus-5-6", stop_reason="end_turn", content=[SimpleNamespace(type="text", text='{"a":"b"}')],
        )
        with patch.object(anthropic.resources.beta.messages.Messages, "create", return_value=reply) as create:
            data, source = ai.complete(1, "t", "s", "p", ai.obj(a=ai.STR), [("Segundo 1", b"jpg")])
            self.assertEqual(data, {"a": "b"})
            args = create.call_args.kwargs
            self.assertEqual(args["output_config"]["format"]["type"], "json_schema")
            self.assertNotIn("temperature", args)
            self.assertAlmostEqual(ai.overview(1)["usage"][0]["cost"], 0.006)
            reply.stop_reason = "refusal"
            with self.assertRaises(ai.AIError):
                ai.complete(1, "t", "s", "p", ai.obj(a=ai.STR))

    def test_provider_secret_never_returns(self):
        self.openai()
        web = self.client()
        r = web.get("/api/1/ai")
        self.assertNotIn("clave-openai", r.text)
        self.assertEqual(r.json()["providers"][0]["has_key"], 1)
        # Cambiar la dirección obliga a escribir la clave otra vez.
        body = {"kind": "openai", "base_url": "https://malo.com/v1", "model": "m", "provider": 1}
        self.assertEqual(web.post("/api/1/ai/providers", json=body).status_code, 422)
        self.assertEqual(web.get("/api/2/ai").json()["providers"], [])
        self.assertEqual(web.delete("/api/2/ai/providers/1").status_code, 404)
        self.provider(("GET", "/models", (401, {"error": {"message": "clave inválida"}})))
        self.assertEqual(web.get("/api/1/ai/providers/1/models").status_code, 502)

    def test_refine_keeps_what_was_not_asked(self):
        vid = self.video()
        self.openai()
        self.provider(("POST", "/chat/completions", chat(option("Nuevo", descripcion="Retocada"))))
        r = copywriter.refine(1, vid, "TikTok", "title", "Viejo", "Original", "#a")
        self.assertEqual((r["title"], r["description"], r["hashtags"]), ("Nuevo", "Original", "#a"))
        self.assertEqual(posts.listing(1), [])

    def test_ocr_reads_real_text(self):
        if not ai.local_engines()["ocr"]:
            self.skipTest("requirements-ai.txt no está instalado")
        import subprocess

        path = systems.settings.root / "texto.jpg"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=white:s=720x400", "-frames:v", "1",
             "-vf", "drawtext=text='AGENDA TU AUDITORIA':fontsize=48:x=40:y=170", path], check=True)
        found = analysis.read_screen([(0, path.read_bytes())])["lines"]
        self.assertIn("AUDITORIA", " ".join(x["text"] for x in found).upper())

    def test_local_whisper_receives_decoded_audio(self):
        if not ai.local_engines()["whisper"]:
            self.skipTest("requirements-ai.txt no está instalado")
        import faster_whisper

        part = SimpleNamespace(start=0.0, end=1.0, text=" Hola", words=None)
        with patch.object(faster_whisper, "WhisperModel") as model, patch.dict(analysis._whisper, clear=True):
            model.return_value.transcribe.return_value = ([part], SimpleNamespace(language="es"))
            ai.configure(1, transcriber="local:tiny", ocr=False)
            r = analysis.analyze(1, self.video())
            samples = model.return_value.transcribe.call_args.args[0]
        self.assertEqual(r["transcripcion"]["text"], "Hola")
        self.assertEqual(samples.dtype.name, "float32")
        self.assertAlmostEqual(len(samples) / 16000, 4, delta=0.2)

    def test_uploads_are_prepared_for_every_network(self):
        """Subir varios archivos deja un borrador por cuenta y nunca aprueba ni envía."""
        self.openai()
        for i, network in enumerate(("Instagram", "Facebook", "YouTube", "TikTok")):
            self.account(network, str(i))
        ai.configure(1, transcriber="off", ocr=False)
        fake = self.provider(("POST", "/chat/completions", lambda url, kw: chat(
            {n: [option("Para " + n)] for n in ("instagram", "facebook", "youtube", "tiktok")}
            if "instagram" in json.dumps(kw["json"]["response_format"]) else COMPREHENSION
        )))
        wide = media.new_path(1, ".mov")
        media.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:r=10:d=4", "-f", "lavfi", "-i", "sine=440:d=4", "-c:v", "mpeg4", "-c:a", "aac", wide], 30)
        w = self.client()
        ids = [
            w.post("/api/1/videos", files={"file": ("clip.mov", wide.read_bytes())}).json(),
            w.post("/api/1/videos", files={"file": ("reel.mp4", media.path_of(1, self.video()).read_bytes())}).json(),
        ]
        self.advance(2)
        copies = [v for v in media.library(1) if v["parent"] == ids[0]]
        self.assertEqual(len(copies), 1)
        self.assertEqual((copies[0]["width"], copies[0]["height"], copies[0]["info"]["vcodec"], copies[0]["info"]["container"]), (1080, 1920, "h264", "mp4"))
        self.assertAlmostEqual(analysis.technical(media.path_of(1, copies[0]["id"]), 4, True)["loudness"], -14, delta=2.5)
        made = [p for p in posts.listing(1) if p["video"] == copies[0]["id"]]
        self.assertEqual({p["network"]: p["title"] for p in made}, {n: "Para " + n.lower() for n in ("Instagram", "Facebook", "YouTube", "TikTok")})
        self.assertEqual({p["status"] for p in posts.listing(1)}, {"review"})
        self.assertFalse(any(p["video"] == ids[0] for p in posts.listing(1)))
        self.assertEqual(len(posts.listing(1)), 8)
        self.assertTrue(all("/chat/completions" in url for _, url, _ in fake.calls))
        # Repetir no duplica ni archivos ni textos.
        w.post(f"/api/1/videos/{ids[0]}/prepare").raise_for_status()
        self.advance()
        self.assertEqual(sum(v["parent"] == ids[0] for v in media.library(1)), 1)
        self.assertEqual(len(posts.listing(1)), 8)

    def test_network_file_only_changes_when_needed(self):
        good = {"width": 1080, "height": 1920, "duration": 30, "info": {"container": "mp4", "vcodec": "h264", "acodec": "aac", "fps": 30}}
        self.assertEqual(media.network_changes(good, -14.5), ([], False))
        self.assertEqual(media.network_changes(good, -25), ([], True))
        self.assertEqual(media.network_changes(good, -70), ([], False))
        self.assertEqual(media.network_changes({**good, "width": 2160, "height": 3840})[0], ["scale"])
        self.assertEqual(media.network_changes({**good, "width": 1920, "height": 1080})[0], ["vertical"])
        self.assertEqual(media.network_changes({**good, "width": 1920, "height": 1080, "duration": 600})[0], [])

    def test_grounding(self):
        found = platforms.unsupported("Ahorra 40 % en 3 días, garantizado", "en 3 días verás cambios")
        self.assertEqual(len(found), 2)
        self.assertEqual(platforms.unsupported("Plan de S/ 1,200", "cuesta 1200 soles"), [])


class Results(Case):
    def published(self, n, hook, views):
        vid = self.video()
        acc = systems.accounts(1)[0]["id"]
        p = posts.draft(1, vid, acc, f"Título {n}", "Texto")["id"]
        posts.approval(1, p, 1, True)
        posts.publish(1, p, 2)
        now = time.time()
        with db(write=True) as c:
            c.execute("INSERT INTO proposals(brand,video,network,data,at) VALUES(1,?,'Instagram',?,0)", (vid, json.dumps([{"title": f"Título {n}", "description": "Texto", "hook": hook, "cta": ""}])))
            c.execute("UPDATE posts SET status='sending' WHERE id=?", (p,))
            c.execute("UPDATE posts SET status='sent',provider_id=?,published_at=? WHERE id=?", (str(n), now - 5 * 86400, p))
            if views is not None:
                c.execute("INSERT INTO metrics(brand,post,at,views,likes) VALUES(1,?,?,?,?)", (p, now, views, views // 10))
        return p

    def test_comparisons_need_enough_samples(self):
        self.account("Instagram")
        self.published(0, "pregunta", None)
        s = insights.summary(1)
        self.assertIsNone(s["totals"]["views"])
        self.assertIsNone(s["posts"][0]["interaction"])
        self.assertIn("no hay datos", s["recommendations"][0]["text"])
        for i, (hook, views) in enumerate([("pregunta", 1000), ("dato", 100)] * 2, 1):
            self.published(i, hook, views)
        self.assertEqual(insights.compare(insights.published(1)), [])
        for i, (hook, views) in enumerate([("pregunta", 1200), ("dato", 90)], 9):
            self.published(i, hook, views)
        best = next(c for c in insights.compare(insights.published(1)) if c["dimension"] == "hook")
        self.assertEqual((best["best"], best["sample"]), ("pregunta", 6))
        self.assertTrue(insights.lessons(1))
        self.assertEqual(insights.summary(1)["totals"]["views"], 3490)
        self.assertEqual(insights.summary(2)["posts"], [])

    def test_collect(self):
        self.account("Instagram", scopes=["instagram_manage_insights"])
        p = self.published(1, "dato", None)
        fake = self.provider(
            ("GET", "/1/insights", {"data": [{"name": "views", "values": [{"value": 50}]}]}),
            ("GET", "/1", {"like_count": 4, "comments_count": 1}),
        )
        self.assertEqual(insights.collect(1, p), {"likes": 4, "comments": 1, "views": 50})
        self.assertEqual(insights.summary(1)["totals"]["views"], 50)
        fake.routes = [("GET", "", httpx.ConnectError("sin red"))]
        self.assertEqual(self.client().post(f"/api/1/posts/{p}/metrics").status_code, 502)
