import { S, api, at, refresh, run, upload } from "../api.js";
import { area, button, check, confirm, copy, dialog, empty, field, fill, h, icon, input, menu, net, note, seconds, select, skeleton, status, tip, toast, toggle } from "../ui.js";
import { PRIVACY, send, sendable } from "./send.js";
import * as batch from "./batch.js";

const LOCKED = ["queued", "sending", "processing", "sent", "inbox", "simulated", "unknown"];
let inBatch;
let root, video, account, info, tab, drafts, player, parts, timer, checking;

export function render(el, [id, list]) {
  root = el;
  leave();
  inBatch = id === "lote";
  if (inBatch) {
    video = parts = null;
    return batch.render(el, list);
  }
  video = S.state.videos.find((v) => v.id === id && v.kind === "video");
  if (!video) return start();
  if (parts?.video !== id) {
    drafts = new Map();
    info = null;
    tab = "analysis";
    account = null;
  }
  parts = { video: id };
  open();
}

export function leave() {
  clearTimeout(timer);
  for (const d of drafts?.values() || []) if (d.dirty) save(d).catch((e) => toast(e.message, "error"));
}

// --------------------------------------------------------------------- inicio
export function uploader(done) {
  const picker = h("input", { type: "file", multiple: true, accept: "video/*,image/png,image/jpeg,.mkv,.ts", hidden: true, onchange: () => take(picker.files) });
  const list = h("div.uploads");
  const zone = h("div.drop", icon("upload"), h("h2", "Arrastra aquí tus videos"), h("p", `MP4, MOV, WebM, MKV o AVI. Hasta ${Math.round(S.info.max_upload / 1048576)} MiB cada uno.`), button("Elegir archivos", () => picker.click(), { kind: "primary" }), picker, list);
  for (const type of ["dragenter", "dragover"]) zone.addEventListener(type, (e) => { e.preventDefault(); zone.classList.add("over"); });
  for (const type of ["dragleave", "drop"]) zone.addEventListener(type, (e) => { e.preventDefault(); if (type === "drop" || !zone.contains(e.relatedTarget)) zone.classList.remove("over"); });
  zone.addEventListener("drop", (e) => take(e.dataTransfer.files));
  async function take(files) {
    const all = [...files];
    picker.value = "";
    const ids = [];
    for (const file of all) {
      const bar = h("progress", { max: 1, value: 0, "aria-label": "Carga de " + file.name });
      const text = h("small", "Subiendo");
      const row = h("div.upload", h("span", file.name), bar, text);
      list.append(row);
      try {
        ids.push(await upload(file, (p) => { bar.value = p; text.textContent = p < 1 ? Math.round(p * 100) + " %" : "Comprobando el archivo"; }));
        text.textContent = "Listo";
        row.classList.add("done");
      } catch (e) {
        text.textContent = e.message;
        row.classList.add("bad");
      }
    }
    // El estado debe incluir los archivos nuevos antes de abrirlos.
    await refresh().catch(() => {});
    if (ids.length) done?.(ids);
    dispatchEvent(new Event("px-refresh"));
  }
  return zone;
}

/** Tras subir: a la revisión del conjunto, o al editor si es uno solo y no hay preparación automática. */
export function uploaded(ids) {
  const videos = ids.filter((id) => S.state.videos.find((v) => v.id === id)?.kind === "video");
  if (videos.length) location.hash = videos.length === 1 && !S.state.automation.analyze_on_upload ? "studio/" + videos[0] : "studio/lote/" + videos.join(",");
}

export function card(v, onclick) {
  return h("button.video-card", { type: "button", onclick }, h("span.thumb", h("img", { src: at(`/videos/${v.id}/thumb`), alt: "", loading: "lazy" }), v.kind === "video" && h("b", seconds(v.duration))), h("strong", v.name), h("small", summary(v)));
}
function summary(v) {
  const n = S.state.posts.filter((p) => p.video === v.id);
  const sent = n.filter((p) => ["sent", "inbox"].includes(p.status)).length;
  return sent ? `Publicado en ${sent}` : n.length ? `${n.length} ${n.length === 1 ? "versión" : "versiones"}` : "Sin textos";
}

function start() {
  const videos = S.state.videos.filter((v) => v.kind === "video").slice(0, 12);
  fill(root, h("header.page", h("div", h("h1", "Estudio de publicación"), h("p", "Sube uno o varios videos, revisa cómo quedan en cada red y publica."))),
    uploader(uploaded),
    batch.pending().length > 0 && h("a.panel.queue", { href: "#studio/lote" }, icon("shield-check"), h("span", h("strong", "Revisar lo que está pendiente"), h("small", batch.pendingText())), icon("chevron-right")),
    videos.length > 0 && h("section", h("h2", "Continúa con uno reciente"), h("div.video-grid", videos.map((v) => card(v, () => (location.hash = "studio/" + v.id))))));
}

// --------------------------------------------------------------------- editor
const targets = () => S.state.accounts;
const postOf = (a) => S.state.posts.find((p) => p.video === video.id && p.account === a);
const jobs = () => S.state.jobs.filter((j) => j.ref.split(":")[0] === video.id);

function draftOf(a) {
  const p = postOf(a.id);
  let d = drafts.get(a.id);
  // El texto en pantalla manda mientras tenga cambios sin guardar.
  if (!d || (!d.dirty && !d.saving && p && p.revision !== d.revision)) {
    const spec = { YouTube: { privacy: "public", made_for_kids: false }, TikTok: { mode: "inbox" }, Instagram: { share_to_feed: true } }[a.network] || {};
    d = p ? { account: a, title: p.title, description: p.description, hashtags: p.hashtags, options: { ...p.options }, revision: p.revision } : { account: a, title: "", description: "", hashtags: "", options: spec, revision: 0 };
    drafts.set(a.id, d);
  }
  return d;
}

function open() {
  account = targets().find((a) => a.id === account)?.id ?? targets()[0]?.id ?? null;
  player = h("video", { src: at("/videos/" + video.id), controls: true, playsinline: true, preload: "metadata", poster: at(`/videos/${video.id}/thumb`) });
  Object.assign(parts, { jobs: h("div"), tabs: h("div.targets", { role: "tablist", "aria-label": "Cuentas de destino" }), editor: h("div.editor"), send: h("aside.panel.shipping"), below: h("section.panel.below"), overlay: h("div.overlay") });
  const more = button("Preparar video", null, { iconName: "scissors" });
  more.addEventListener("click", prepare);
  fill(root,
    h("header.page", h("div", h("a.back", { href: "#studio" }, icon("chevron-left"), "Estudio"), h("h1.name", video.name),
      h("p", [`${video.width} × ${video.height}`, seconds(video.duration), video.info.fps && video.info.fps + " fps", video.recipe && S.info.recipes[video.recipe]].filter(Boolean).join(" · "), video.parent && [" · ", h("a", { href: "#studio/" + video.parent }, "Ver original")])),
      h("div.actions", more, button("Analizar", () => analyze(), { iconName: "wand-sparkles", kind: "primary" }))),
    parts.jobs,
    h("div.studio", h("div.stage", h("div.phone", { class: video.width > video.height ? "wide" : "" }, player, parts.overlay)),
      h("div.compose", parts.tabs, parts.editor), parts.send),
    parts.below);
  drawAll();
  load();

}

async function load() {
  const id = video.id;
  const r = await api(at(`/videos/${id}/detail`));
  if (video?.id !== id) return;
  info = r;
  drawEditor();
  drawBelow();
}

export function update() {
  if (inBatch) return batch.update();
  if (!video) return root.querySelector(".upload") || start();
  const fresh = S.state.videos.find((v) => v.id === video.id);
  if (!fresh) return (location.hash = "studio");
  const had = parts.busy;
  video = fresh;
  const editing = parts.editor.contains(document.activeElement);
  drawJobs();
  drawTabs();
  drawSend();
  const d = account && drafts.get(account);
  const p = account && postOf(account);
  // No se redibuja el editor mientras se escribe.
  if (!editing || (p && d && !d.dirty && (p.revision !== d.revision || p.status !== parts.status))) drawEditor();
  if (had && !parts.busy) load();
}

function drawAll() {
  drawJobs();
  drawTabs();
  drawEditor();
  drawSend();
  drawBelow();
}

function drawJobs() {
  const active = jobs();
  parts.busy = active.length > 0;
  const names = { analyze: "Analizando", generate: "Redactando", prepare: "Preparando para tus redes", render: "Preparando una versión" };
  fill(parts.jobs, active.map((j) => h("div.job", h("strong", names[j.kind] || "Trabajando"), h("span", j.message || "En espera"), h("progress", j.progress ? { max: 1, value: j.progress } : { max: 1 }))));
}

function drawTabs() {
  fill(parts.tabs, targets().map((a) => {
    const p = postOf(a.id);
    return h("button", { type: "button", role: "tab", "aria-selected": String(a.id === account), onclick: () => choose(a.id), title: p ? undefined : "Sin texto" }, net(a.network), h("span", a.label), p && h("i.state", { class: { sent: "success", simulated: "neutral", failed: "error", unknown: "warning", review: "warning", draft: "neutral" }[p.status] || "info" }));
  }), h("a.add", { href: "#accounts", title: "Vincular otra cuenta", "aria-label": "Vincular otra cuenta" }, icon("plus")));
}

function choose(id) {
  const d = drafts.get(account);
  if (d?.dirty) save(d).catch((e) => toast(e.message, "error"));
  account = id;
  drawTabs();
  drawEditor();
}

function drawEditor() {
  const a = targets().find((x) => x.id === account);
  parts.issues = null;
  if (!a) {
    fill(parts.overlay);
    return fill(parts.editor, empty("link", "Aún no hay cuentas en este sistema", "Vincula una cuenta real o crea una de demostración para probar el flujo sin enviar nada.", h("a.btn.primary", { href: "#accounts" }, "Ir a Cuentas sociales")));
  }
  const d = draftOf(a);
  const p = postOf(a.id);
  parts.status = p?.status;
  const spec = S.info.platforms[a.network];
  const locked = p && LOCKED.includes(p.status);
  const frozen = p && ["approved", "scheduled"].includes(p.status);
  if (locked || frozen) {
    overlay(d);
    return fill(parts.editor, h("div.panel", h("div.row", status(p.status), p.permalink && h("a.btn", { href: p.permalink, target: "_blank", rel: "noreferrer" }, icon("external-link"), "Abrir")), p.result && h("p", p.result),
      h("div.reading", p.title && h("h3", p.title), p.description && h("p", p.description), p.hashtags && h("p.tags", p.hashtags)),
      p.status === "inbox" && button("Copiar texto para TikTok", () => copy([p.title, p.description, p.hashtags].filter(Boolean).join("\n\n")), { iconName: "copy" }),
      frozen && [note("info", "Esta versión está aprobada tal como la ves. Para cambiarla hay que retirar la aprobación" + (p.status === "scheduled" ? " y se cancela el horario." : ".")),
        button("Editar y retirar aprobación", () => run("/approval", { post: p.id, revision: p.revision, approve: false }))]));
  }
  const counter = h("span.counter");
  const set = (key) => (e) => { d[key] = e.target.value; touch(d); };
  const title = input({ value: d.title, maxlength: 300, oninput: set("title"), placeholder: { YouTube: "Qué verá la persona y por qué le interesa" }[a.network] || "La línea que detiene el dedo" });
  const text = area({ rows: 7, oninput: set("description") }, d.description);
  const tags = input({ value: d.hashtags, oninput: set("hashtags"), placeholder: "#automatización #ia" });
  const options = info?.proposals[a.network]?.options || [];
  parts.issues = h("div.issues");
  parts.counter = counter;
  const improve = menu(button("Mejorar con IA", null, { iconName: "sparkles", disabled: !S.state.ai_ready, title: S.state.ai_ready ? "" : "Conecta un proveedor en Inteligencia artificial" }), Object.entries(S.info.actions).map(([k, label]) => ({ label, run: () => refine(d, k) })));
  fill(parts.editor,
    p?.status === "failed" && note("error", p.result),
    a.status === "reauthorize" && note("warning", "Esta cuenta necesita una nueva autorización. ", h("a", { href: "#accounts" }, "Resolver")),
    h("div.row", h("span.saved", d.saving ? "Guardando" : d.revision ? "Guardado" : "Sin guardar"), h("div.actions", improve, targets().length > 1 && button("Copiar a las demás redes", () => spread(d), { iconName: "copy" }))),
    field(spec.title.label, title, { counter: h("span.counter", `${d.title.length}/${spec.title.max}`) }),
    field("Descripción", text, { counter }),
    field("Hashtags", tags, { hint: `Entre 1 y ${spec.ideal_hashtags} específicos suelen bastar aquí.` }),
    platformOptions(a, d),
    parts.issues,
    options.length > 0 && h("details.options", { open: !d.description }, h("summary", `${options.length} alternativas para ${a.network}`), options.map((o) => alternative(o, d))),
    options.length > 0 && h("small.muted", "Propuestas de " + info.proposals[a.network].source));
  parts.saved = parts.editor.querySelector(".saved");
  parts.titleCounter = parts.editor.querySelector(".field .counter");
  overlay(d);
  verify(d);
}

function overlay(d) {
  // Vista previa orientativa: cómo se lee el texto sobre el video.
  fill(parts.overlay, h("strong", d.account.label), h("p", [d.title, d.account.network !== "YouTube" && d.description].filter(Boolean).join(" ").slice(0, 110) || "Tu texto aparecerá aquí"), h("small", d.hashtags));
}

function touch(d) {
  d.dirty = true;
  overlay(d);
  parts.titleCounter.textContent = `${d.title.length}/${S.info.platforms[d.account.network].title.max}`;
  parts.saved.textContent = "Cambios sin guardar";
  clearTimeout(timer);
  timer = setTimeout(() => save(d).catch((e) => (parts.saved.textContent = e.message)), 900);
}

async function save(d) {
  if (d.saving) return d.saving;
  if (!d.dirty || !(d.title.trim() || d.description.trim())) return;
  clearTimeout(timer);
  d.dirty = false;
  const brand = S.brand;
  const sent = { video: video.id, account: d.account.id, title: d.title, description: d.description, hashtags: d.hashtags, options: d.options, revision: d.revision };
  d.saving = api(at("/draft", brand), sent);
  try {
    d.revision = (await d.saving).revision;
    if (account === d.account.id && parts.saved) parts.saved.textContent = "Guardado";
  } catch (e) {
    d.dirty = e.status !== 409;
    if (e.status === 409) drafts.delete(d.account.id);
    throw e;
  } finally {
    d.saving = null;
  }
  if (d.dirty) return save(d);
  verify(d);
  dispatchEvent(new Event("px-refresh"));
}

async function verify(d) {
  if (!parts.issues || !(d.title || d.description)) return;
  const mine = (checking = {});
  const r = await api(at("/check"), { video: video.id, account: d.account.id, title: d.title, description: d.description, hashtags: d.hashtags, options: d.options }).catch(() => null);
  if (!r || mine !== checking || account !== d.account.id || !parts.issues) return;
  parts.counter.textContent = `${r.size}/${r.max}`;
  parts.counter.classList.toggle("bad", r.size > r.max);
  fill(parts.issues, r.issues.map((i) => note(i.level, i.message)));
}

function platformOptions(a, d) {
  const set = (key, value) => { value === undefined ? delete d.options[key] : (d.options[key] = value); touch(d); };
  const flag = (key, label, hint) => toggle(label, !!d.options[key], (on) => set(key, on), hint);
  const items = [];
  if (a.network === "YouTube") {
    items.push(field("Visibilidad", select(["public", "unlisted", "private"].map((v) => [v, PRIVACY[v]]), d.options.privacy, { onchange: (e) => set("privacy", e.target.value) }), { hint: "Google deja en privado los videos de proyectos que aún no auditó." }));
    items.push(flag("made_for_kids", "Es contenido para niños", "YouTube exige declararlo."), flag("ai_generated", "Contiene escenas realistas creadas o alteradas con IA"));
  }
  if (a.network === "Instagram") items.push(flag("share_to_feed", "Mostrar también en el perfil"));
  if (a.network === "TikTok") {
    const creator = h("div");
    const direct = S.state.clients.tiktok?.direct && a.scopes.includes("video.publish");
    items.push(field("Forma de envío", select([["inbox", "A mi bandeja: lo termino en la app"], ...(direct || a.demo ? [["direct", "Publicar directamente"]] : [])], d.options.mode, { onchange: (e) => { set("mode", e.target.value); if (e.target.value === "inbox") delete d.options.privacy; drawEditor(); } }), { hint: direct ? undefined : "La publicación directa requiere el permiso video.publish en tu app de TikTok." }));
    if (d.options.mode === "direct") {
      items.push(creator, flag("disable_comment", "Desactivar comentarios"), flag("disable_duet", "Desactivar dúos"), flag("disable_stitch", "Desactivar pegar"), flag("own_brand", "Promociona mi propia marca"), flag("branded_content", "Es colaboración pagada con otra marca"), flag("ai_generated", "Contenido generado con IA"));
      const draw = (levels, who) => fill(creator, who && h("p.muted", "Se publicará como ", h("strong", who)), field("Quién puede verlo", select([["", "Elige una opción"], ...levels.map((v) => [v, PRIVACY[v] || v])], d.options.privacy || "", { onchange: (e) => set("privacy", e.target.value || undefined) })));
      if (a.demo) draw(["PUBLIC_TO_EVERYONE", "SELF_ONLY"]);
      else {
        fill(creator, skeleton(1));
        api(at(`/accounts/${a.id}/creator`)).then((c) => draw(c.privacy_level_options, c.creator_nickname), (e) => fill(creator, note("error", e.message)));
      }
    }
  }
  if (S.info.platforms[a.network].cover) {
    const label = h("span.muted", d.options.cover === undefined ? "La elige la red" : `Segundo ${d.options.cover}`);
    items.push(h("div.row.cover", h("span", "Portada: ", label), button("Usar el fotograma actual", () => { const t = Math.round(player.currentTime * 100) / 100; set("cover", t); label.textContent = `Segundo ${t}`; }, { iconName: "image" })));
  }
  return items.length ? h("fieldset.platform", h("legend", "Opciones de " + a.network), items) : null;
}

function alternative(o, d) {
  return h("article.alt", h("h4", o.title), h("p", o.description), o.hashtags && h("p.tags", o.hashtags), o.reason && h("small", o.reason), o.warnings.map((w) => note("warning", w)),
    button("Usar esta", () => { Object.assign(d, { title: o.title, description: o.description, hashtags: o.hashtags }); d.dirty = true; drawEditor(); return save(d); }, { iconName: "check" }));
}

async function refine(d, action) {
  let request = "";
  if (action === "tone") {
    request = prompt("¿Qué tono quieres? Por ejemplo: más cercano y con humor.") || "";
    if (!request) return;
  }
  parts.saved.textContent = "Escribiendo una propuesta";
  let r;
  try {
    r = await api(at("/refine"), { video: video.id, network: d.account.network, action, title: d.title, description: d.description, hashtags: d.hashtags, request });
  } finally {
    parts.saved.textContent = d.revision ? "Guardado" : "Sin guardar";
  }
  const box = dialog("Propuesta: " + S.info.actions[action], h("div.compare", h("div", h("h3", "Actual"), h("strong", d.title), h("p", d.description), h("p.tags", d.hashtags)), h("div", h("h3", "Propuesta"), h("strong", r.title), h("p", r.description), h("p.tags", r.hashtags), h("small.muted", r.reason), r.warnings.map((w) => note("warning", w)))), { wide: true });
  box.el.querySelector(".dialog-body").append(h("div.actions", button("Descartar", () => box.close()), button("Usar propuesta", async () => {
    Object.assign(d, { title: r.title, description: r.description, hashtags: r.hashtags, dirty: true });
    box.close();
    drawEditor();
    await save(d);
  }, { kind: "primary" })));
}

async function spread(d) {
  const free = targets().filter((a) => a.id !== d.account.id && !postOf(a.id));
  if (!free.length) return toast("Las demás cuentas ya tienen su propio texto.", "warning");
  if (!(await confirm("Copiar como punto de partida", `Se copiará a ${free.map((a) => `${a.network} (${a.label})`).join(", ")}. Conviene adaptar cada texto a su red antes de aprobar.`, "Copiar"))) return;
  for (const a of free) {
    const other = draftOf(a);
    Object.assign(other, { title: d.title, description: d.description, hashtags: d.hashtags, dirty: true });
    await save(other).catch((e) => toast(`${a.network}: ${e.message}`, "error"));
  }
}

// --------------------------------------------------------------------- envío
function drawSend() {
  const items = targets().map((a) => [a, postOf(a.id)]);
  const ready = items.filter(([, p]) => p && sendable(p)).map(([, p]) => p);
  fill(parts.send, h("h2", "Destinos"),
    items.length ? h("ul", items.map(([a, p]) => h("li", h("button", { type: "button", onclick: () => choose(a.id) }, net(a.network), h("span", h("strong", a.label), p ? status(p.status) : h("small.muted", "Sin texto")))))) : h("p.muted", "Sin cuentas."),
    button("Revisar y publicar", async () => {
      for (const d of drafts.values()) if (d.dirty) await save(d);
      send(S.state.posts.filter((p) => p.video === video.id && sendable(p)));
    }, { kind: "primary block", iconName: "send", disabled: !ready.length }),
    h("small.muted", ready.length ? "Verás cada cuenta y su texto antes de confirmar." : "Escribe el texto de al menos una red para continuar."));
}

// ------------------------------------------------------------------ análisis
async function analyze(force = false) {
  const ready = S.state.ai_ready;
  const write = check("Redactar propuestas para mis redes al terminar", ready, null, { disabled: !ready });
  const again = check("Repetir desde cero, aunque ya exista un análisis", force);
  const d = dialog("Analizar video", [h("p", "Se miden escenas y audio, se transcribe la voz y se lee el texto en pantalla. Los resultados se guardan y no se repiten para el mismo archivo."),
    !ready && note("info", "Sin proveedor de IA se hará la parte local. La comprensión y los textos los puede aportar tu asistente por MCP o un proveedor que conectes en ", h("a", { href: "#ai", onclick: () => d.close() }, "Inteligencia artificial"), "."),
    write, again, h("div.actions", button("Cancelar", () => d.close()), button("Analizar", async () => {
      await run(`/videos/${video.id}/analyze`, { force: again.input.checked, generate: write.input.checked });
      d.close();
    }, { kind: "primary" }))]);
}

function drawBelow() {
  if (!info) return fill(parts.below, skeleton(2));
  const names = { analysis: "Análisis", transcript: "Transcripción" };
  const body = h("div");
  fill(parts.below, h("div.tabs", { role: "tablist" }, Object.entries(names).map(([k, label]) => h("button", { type: "button", role: "tab", "aria-selected": String(tab === k), onclick: () => { tab = k; drawBelow(); } }, label))), body);
  ({ analysis: analysisTab, transcript: transcriptTab })[tab](body, info.analysis);
}

const jump = (t) => h("button.time", { type: "button", onclick: () => { player.currentTime = t; player.scrollIntoView({ block: "nearest" }); } }, seconds(t));

function analysisTab(body, a) {
  const c = a.comprension;
  if (!a.tecnica && !c) return fill(body, empty("wand-sparkles", "Este video todavía no se analizó", "El análisis detecta escenas, voz y texto en pantalla para redactar a partir de lo que el video realmente dice.", button("Analizar", () => analyze(), { kind: "primary" })));
  const list = (title, items) => items?.length > 0 && h("div", h("h3", title), h("ul.plain", items.map((x) => h("li", x))));
  fill(body, a.avisos?.problems.map((p) => note("warning", p)),
    a.tecnica && h("div.timeline", { "aria-label": `${a.tecnica.scenes.length} escenas` }, a.tecnica.scenes.map((s, i) => {
      const el = h("button", { type: "button", style: { "flex-grow": s.end - s.start }, "aria-label": `Escena ${i + 1}`, onclick: () => (player.currentTime = s.start) });
      return tip(el, `Escena ${i + 1} · ${seconds(s.start)} a ${seconds(s.end)}`);
    })),
    a.tecnica && h("p.muted", `${a.tecnica.scenes.length} ${a.tecnica.scenes.length === 1 ? "escena" : "escenas"}`, a.tecnica.loudness != null && ` · Volumen ${a.tecnica.loudness} LUFS`, a.tecnica.silences?.length > 0 && ` · ${a.tecnica.silences.length} silencios de más de 0,8 s`),
    c && h("div.insight", h("div.lead", h("h3", c.tema), h("p", c.resumen), h("dl", [["Mensaje", c.mensaje_principal], ["Público", c.publico], ["Tono", c.tono], ["Imagen", c.contexto_visual]].map(([k, v]) => v && [h("dt", k), h("dd", v)]))),
      h("div", h("h3", "Gancho"), h("p", c.gancho.texto && `«${c.gancho.texto}» `, h("span.tag", c.gancho.tipo)), h("p.muted", c.gancho.evaluacion)),
      list("Datos que sí aparecen en el video", c.hechos_verificables), list("Productos o servicios", c.productos_servicios), list("Mejoras sugeridas", c.mejoras),
      c.momentos.length > 0 && h("div", h("h3", "Momentos clave"), h("ul.plain", c.momentos.map((m) => h("li", jump(m.segundo), " ", m.descripcion))))),
    a.ocr?.lines.length > 0 && h("div", h("h3", "Texto en pantalla"), h("p", a.ocr.lines.map((l) => l.text).join(" · "))),
    c && h("small.muted", "Comprensión generada por IA (" + a.sources.comprension.source + "). Compruébala antes de usarla."));
}

function transcriptTab(body, a) {
  const t = a.transcripcion;
  if (!t?.segments?.length) return fill(body, t?.text ? h("p", t.text) : empty("message-square-text", "Sin transcripción", t?.reason ? "Motivo: " + t.reason + "." : "Analiza el video para transcribir la voz."));
  const rows = t.segments.map((s) => ({ ...s }));
  const save = button("Guardar correcciones", async () => { await run(`/videos/${video.id}/transcript`, { segments: rows }, "PUT", "Transcripción guardada"); await load(); }, { kind: "primary", disabled: true });
  fill(body, h("div.row", h("span.muted", "Corrige lo que haga falta: se usa para los subtítulos y los textos."), h("div.actions", h("a.btn", { href: at(`/videos/${video.id}/srt`), download: "subtitulos.srt" }, icon("download"), "Descargar SRT"), save)),
    h("div.transcript", rows.map((s) => h("div", jump(s.start), h("textarea", { rows: 1, value: s.text, "aria-label": `Texto en ${seconds(s.start)}`, oninput: (e) => { s.text = e.target.value; save.disabled = false; } })))));
}

function prepare() {
  const has = info?.analysis.transcripcion?.segments?.length;
  const d = dialog("Preparar una versión", [h("p", "Crea un archivo nuevo y conserva el original. Revisa el resultado antes de aprobarlo: cada versión lleva sus propios textos."),
    h("div.recipes", Object.entries(S.info.recipes).map(([k, label]) => button(label, async () => {
      await run(`/videos/${video.id}/render`, { recipe: k }, undefined, "Preparación en marcha. Te avisaré al terminar.");
      d.close();
    }, { iconName: { vertical_blur: "crop", vertical_crop: "crop", square: "crop", subtitles: "captions", loudness: "mic" }[k] || "film", disabled: k === "subtitles" && !has }))),
    !has && h("small.muted", "Los subtítulos necesitan una transcripción."),
    h("a.btn", { href: at(`/videos/${video.id}?download=true`), download: "" }, icon("download"), "Descargar este archivo")]);
}
