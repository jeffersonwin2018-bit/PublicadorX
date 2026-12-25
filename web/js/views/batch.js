// Revisión de un conjunto: cada video con el texto de cada red, editable, y un solo botón para publicar.
import { S, api, at, refresh, run } from "../api.js";
import { area, button, check, empty, field, fill, h, icon, input, net, note, seconds, status, toast } from "../ui.js";
import { send, sendable } from "./send.js";

const HEAVY = ["prepare", "analyze", "generate", "render"];
let root, ids, cards, list, bar;
const skipped = new Set(); // Publicaciones que el propietario desmarcó.
const saving = new Set();
const checks = new Map(); // «publicación:revisión» → avisos.

const postsOf = (id) => S.state.posts.filter((p) => p.video === id);
const jobOf = (id) => S.state.jobs.find((j) => HEAVY.includes(j.kind) && j.ref.split(":")[0] === id);
/** La copia adaptada sustituye al original salvo que ya se trabaje sobre él. */
function final(id) {
  if (postsOf(id).length) return id;
  return S.state.videos.find((v) => v.parent === id && v.recipe === "networks")?.id ?? id;
}
export const pending = () => [...new Set(S.state.posts.filter(sendable).map((p) => p.video))];
export function pendingText() {
  const n = S.state.posts.filter(sendable).length;
  const v = pending().length;
  return `${v} ${v === 1 ? "video" : "videos"}, ${n} ${n === 1 ? "publicación" : "publicaciones"}`;
}

export function render(el, wanted) {
  root = el;
  ids = wanted ? wanted.split(",") : null;
  cards = new Map();
  list = h("div.batch");
  // Los botones no se vuelven a crear: un guardado que termina a mitad de un clic no debe perderlo.
  bar = { text: h("span"), later: button("Programar", () => go("schedule"), { iconName: "calendar-clock" }), now: button("Publicar", () => go("now"), { kind: "primary", iconName: "send" }) };
  bar.el = h("div.batch-bar", bar.text, h("div.actions", bar.later, bar.now));
  fill(root, h("header.page", h("div", h("a.back", { href: "#studio" }, icon("chevron-left"), "Estudio"), h("h1", "Revisar y publicar"), h("p", "Así quedará cada video en cada red. Corrige lo que quieras y publica todo junto."))), list, bar.el);
  update();
}

export function update() {
  const videos = (ids || pending()).map((id) => [id, S.state.videos.find((v) => v.id === final(id))]).filter(([, v]) => v?.kind === "video");
  bar.el.hidden = !videos.length;
  if (!videos.length) return fill(list, empty("clapperboard", "Nada por revisar", "Sube uno o varios videos y aparecerán aquí ya preparados.", h("a.btn.primary", { href: "#studio" }, "Subir videos")));
  if (!cards.size) fill(list);
  for (const [id, v] of videos) {
    const job = jobOf(id) || jobOf(v.id);
    const signature = JSON.stringify([v.id, job, postsOf(v.id).map((p) => [p.id, p.revision, p.status, p.result, p.permalink]), S.state.accounts.map((a) => [a.id, a.status])]);
    let c = cards.get(id);
    if (!c) {
      c = { el: h("article.panel.batch-item") };
      cards.set(id, c);
      list.append(c.el);
    }
    // No se redibuja lo que se está escribiendo.
    if (c.signature === signature || c.el.contains(document.activeElement) && document.activeElement.matches("input:not([type=checkbox]),textarea")) continue;
    c.signature = signature;
    draw(c.el, v, id, job);
  }
  drawBar();
}

function draw(el, v, id, job) {
  const posts = postsOf(v.id);
  const missing = S.state.accounts.filter((a) => !posts.some((p) => p.account === a.id));
  fill(el,
    h("div.batch-video", h("video", { src: at("/videos/" + v.id), controls: true, playsinline: true, preload: "none", poster: at(`/videos/${v.id}/thumb`) })),
    h("div.batch-body",
      h("header", h("div", h("h2", v.name), h("small.muted", `${v.width} × ${v.height} · ${seconds(v.duration)}`, v.recipe === "networks" && " · adaptado a todas las redes")), h("a.btn", { href: "#studio/" + v.id }, icon("pencil"), "Abrir en el editor")),
      job && h("div.job", h("strong", "Preparando"), h("span", job.message || "En espera"), h("progress", job.progress ? { max: 1, value: job.progress } : { max: 1 })),
      !job && !S.state.accounts.length && note("info", "Este sistema no tiene cuentas. ", h("a", { href: "#accounts" }, "Vincular una cuenta")),
      !job && S.state.accounts.length > 0 && !posts.length && noTexts(v),
      posts.map((p) => destination(p, v)),
      !job && posts.length > 0 && missing.length > 0 && h("p.muted", "Sin texto: ", missing.map((a) => `${a.network} (${a.label})`).join(", "), ". ", S.state.ai_ready && button("Escribir los que faltan", () => run(`/videos/${v.id}/generate`, { networks: [...new Set(missing.map((a) => a.network))] })))));
}

function noTexts(v) {
  if (S.state.ai_ready) return note("warning", "Todavía no tiene textos. ", button("Preparar para mis redes", () => run(`/videos/${v.id}/prepare`, {}), { iconName: "wand-sparkles" }));
  return note("warning", "Falta quien escriba los textos: ", h("a", { href: "#ai" }, "conecta una IA"), ", pídeselos a ", h("a", { href: "#integrations" }, "tu asistente por MCP"), " o ", h("a", { href: "#studio/" + v.id }, "escríbelos tú"), ".");
}

function destination(p, v) {
  const spec = S.info.platforms[p.network];
  const issues = h("div.issues");
  const head = (...extra) => h("div.row", extra, net(p.network), h("strong", p.label), p.demo && h("span.tag", "Demostración"), status(p.status), p.permalink && h("a.btn", { href: p.permalink, target: "_blank", rel: "noreferrer" }, icon("external-link"), "Abrir"));
  if (!["draft", "review", "failed"].includes(p.status)) return h("section.batch-post", head(sendable(p) && picker(p)), p.result && h("p", p.result), h("p", [p.title, p.description].filter(Boolean).join(" — ")), p.hashtags && h("p.tags", p.hashtags));
  const title = input({ value: p.title, maxlength: 300 });
  const text = area({ rows: 3 }, p.description);
  const tags = input({ value: p.hashtags });
  const saved = h("small.muted");
  const save = async () => {
    if (title.value === p.title && text.value === p.description && tags.value === p.hashtags) return;
    saved.textContent = "Guardando";
    const request = api(at("/draft"), { video: v.id, account: p.account, title: title.value, description: text.value, hashtags: tags.value, options: p.options, revision: p.revision });
    saving.add(request);
    try {
      const r = await request;
      Object.assign(p, { title: title.value, description: text.value, hashtags: tags.value, revision: r.revision });
      saved.textContent = "Guardado";
      verify(p, issues);
      dispatchEvent(new Event("px-refresh"));
    } catch (e) {
      saved.textContent = e.message;
      toast(e.message, "error");
    } finally {
      saving.delete(request);
    }
  };
  for (const el of [title, text, tags]) el.addEventListener("change", save);
  verify(p, issues);
  return h("section.batch-post", head(picker(p), saved), p.status === "failed" && note("error", p.result),
    field(spec.title.label, title), field("Descripción", text), field("Hashtags", tags), issues);
}

const picker = (p) => check("", !skipped.has(p.id), (on) => { on ? skipped.delete(p.id) : skipped.add(p.id); drawBar(); }, { "aria-label": `Incluir ${p.network} ${p.label}` });

async function verify(p, el) {
  const key = p.id + ":" + p.revision;
  if (!checks.has(key)) checks.set(key, api(at("/check"), { video: p.video, account: p.account, title: p.title, description: p.description, hashtags: p.hashtags, options: p.options }).then((r) => r.issues, () => []));
  const found = await checks.get(key);
  fill(el, found.map((i) => note(i.level, i.message)));
  checks.set(key, found);
  drawBar();
}

function ready() {
  const shown = new Set((ids || pending()).map(final));
  const order = [...shown];
  const all = S.state.posts.filter((p) => shown.has(p.video) && sendable(p)).sort((a, b) => order.indexOf(a.video) - order.indexOf(b.video));
  const blocked = all.filter((p) => { const c = checks.get(p.id + ":" + p.revision); return Array.isArray(c) && c.some((i) => i.level === "error"); });
  return { chosen: all.filter((p) => !skipped.has(p.id) && !blocked.includes(p)), blocked };
}

function drawBar() {
  const { chosen, blocked } = ready();
  const working = (ids || pending()).filter((id) => jobOf(id) || jobOf(final(id))).length;
  const videos = new Set(chosen.map((p) => p.video)).size;
  const text = [chosen.length ? `${chosen.length} ${chosen.length === 1 ? "publicación" : "publicaciones"} de ${videos} ${videos === 1 ? "video" : "videos"}` : blocked.length || working || S.state.posts.some((p) => sendable(p) && ids?.map(final).includes(p.video)) ? "Nada seleccionado" : S.state.posts.some((p) => ids?.map(final).includes(p.video)) ? "Todo enviado. El resultado de cada red está arriba" : "Nada listo todavía", working && `${working} en preparación`, blocked.length && `${blocked.length} con errores que corregir`].filter(Boolean).join(" · ");
  bar.text.textContent = text;
  bar.later.disabled = bar.now.disabled = !chosen.length;
}

async function go(mode) {
  // Lo recién escrito debe quedar guardado antes de mostrar lo que se aprueba. Si falla, no se sigue.
  document.activeElement?.blur();
  await Promise.all(saving);
  await refresh();
  send(ready().chosen, mode);
}
