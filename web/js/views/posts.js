import { S, ago, api, at, local, run, when } from "../api.js";
import { button, confirm, copy, count, dialog, empty, field, fill, h, icon, input, net, note, skeleton, status, toast } from "../ui.js";
import { send, sendable } from "./send.js";

const FILTERS = [["all", "Todas", null], ["draft", "Borradores", ["draft"]], ["review", "Pendientes de aprobación", ["review"]], ["approved", "Aprobadas", ["approved"]], ["scheduled", "Programadas", ["scheduled"]], ["processing", "Procesando", ["queued", "sending", "processing"]], ["sent", "Publicadas", ["sent", "inbox", "simulated"]], ["failed", "Fallidas", ["failed"]], ["unknown", "Por verificar", ["unknown"]]];
let filter = "all", search = "", root;
const picked = new Set();

export function render(el, [wanted]) {
  root = el;
  if (FILTERS.some((f) => f[0] === wanted)) filter = wanted;
  const all = S.state.posts;
  const test = (f, p) => !f[2] || f[2].includes(p.status);
  const list = h("div.post-list");
  fill(root, h("header.page", h("div", h("h1", "Publicaciones"), h("p", "Cada red tiene su propio estado y su propio resultado.")), button("Nueva publicación", () => (location.hash = "studio"), { kind: "primary", iconName: "plus" })),
    h("div.filters", h("div.pills", FILTERS.map((f) => { const n = all.filter((p) => test(f, p)).length; return (n > 0 || f[0] === "all" || f[0] === filter) && h("button", { type: "button", "aria-pressed": String(f[0] === filter), onclick: () => { filter = f[0]; picked.clear(); render(root, []); } }, f[1], h("b", n)); })),
      input({ type: "search", placeholder: "Buscar por texto o cuenta", "aria-label": "Buscar", value: search, oninput: (e) => { search = e.target.value; draw(); } })), list);
  function draw() {
    const q = search.toLowerCase();
    const items = all.filter((p) => test(FILTERS.find((f) => f[0] === filter), p) && `${p.title} ${p.description} ${p.label} ${p.network} ${p.video_name}`.toLowerCase().includes(q));
    for (const id of picked) if (!items.some((p) => p.id === id && sendable(p))) picked.delete(id);
    const bar = h("div.bulk", { hidden: !picked.size }, `${picked.size} seleccionadas`, button("Revisar y publicar", () => send(all.filter((p) => picked.has(p.id))), { kind: "primary" }));
    fill(list, bar, items.length ? items.map((p) => h("article.post", sendable(p) ? h("input", { type: "checkbox", checked: picked.has(p.id), "aria-label": "Seleccionar", onchange: (e) => { e.target.checked ? picked.add(p.id) : picked.delete(p.id); draw(); } }) : h("span"),
      h("img", { src: at(`/videos/${p.video}/thumb`), alt: "", loading: "lazy" }), h("button.open", { type: "button", onclick: () => detail(p.id) }, h("strong", p.title || p.description.slice(0, 80)), h("small", net(p.network), p.label, " · ", moment(p)), p.result && h("p", p.result)), status(p.status)))
      : empty("send", search ? "Ningún resultado" : "Nada en esta sección", search ? "Prueba con otras palabras." : "Las publicaciones aparecen aquí cuando escribes su texto en el Estudio."));
  }
  draw();
}

const moment = (p) => (p.scheduled_at ? when(p.scheduled_at) : p.published_at ? when(p.published_at) : "editada " + ago(p.updated_at));

export function detail(id) {
  const body = h("div.detail", skeleton(3));
  const d = dialog("Publicación", body, { wide: true });
  const act = (fn) => async () => { await fn(); d.close(); };
  api(at("/posts/" + id)).then((x) => {
    const p = S.state.posts.find((q) => q.id === id);
    if (!p) return d.close();
    const time = input({ type: "datetime-local", min: local(), value: p.scheduled_at ? local(p.scheduled_at) : local(Date.now() / 1000 + 3600) });
    const link = input({ type: "url", placeholder: "https://… (opcional)" });
    fill(body, h("div.detail-head", h("img", { src: at(`/videos/${p.video}/thumb`), alt: "" }), h("div", h("div.row", net(p.network), h("strong", p.label), status(p.status)), h("h3", p.title), h("p", p.description), h("p.tags", p.hashtags), h("small.muted", moment(p), p.demo && " · Cuenta de demostración"))),
      p.result && note({ failed: "error", unknown: "warning", sent: "success" }[p.status] || "info", p.result),
      ["draft", "review"].includes(p.status) && x.issues.map((i) => note(i.level, i.message)),
      p.status === "scheduled" && h("div.inline", field("Fecha y hora", time, { hint: S.state.profile.timezone }), button("Cambiar", act(() => run("/schedule", { post: id, revision: p.revision, when: time.value }, undefined, "Horario actualizado")), {}), button("Cancelar programación", act(() => run("/unschedule", { post: id }, undefined, "Programación cancelada. Sigue aprobada.")), { kind: "danger" })),
      p.status === "unknown" && h("div.panel", h("h3", "¿Se publicó?"), h("p", `El proveedor no confirmó el resultado. PublicadorX lo sigue consultando. Abre ${p.network} y compruébalo antes de reintentar, para no publicarlo dos veces.`), field("Enlace", link), h("div.actions", button("No se publicó", act(() => run("/resolve", { post: id, published: false })), {}), button("Sí, está publicada", act(() => run("/resolve", { post: id, published: true, permalink: link.value })), { kind: "primary" }))),
      p.status === "inbox" && h("div.actions", button("Copiar texto para TikTok", () => copy([p.title, p.description, p.hashtags].filter(Boolean).join("\n\n")), { iconName: "copy", kind: "primary" })),
      x.versions.length > 1 && h("details", h("summary", `${x.versions.length} versiones`), x.versions.map((v) => h("div.version", h("small", `Revisión ${v.revision} · ${v.author === "owner" ? "tú" : v.author} · ${when(v.at)}`), h("strong", v.title), h("p", v.description)))),
      x.attempts.length > 0 && h("details", { open: ["failed", "unknown"].includes(p.status) }, h("summary", "Intentos de envío"), h("ul.plain", x.attempts.map((a) => h("li", h("small", when(a.started_at)), " ", { sent: "Publicada", processing: "Aceptada", inbox: "En bandeja", not_published: "Rechazada", unknown: "Sin confirmación", retry: "Se reintentó" }[a.outcome] || "En curso", a.detail && ": " + a.detail)))),
      x.approval[0] && h("p.muted", icon("shield-check"), ` Aprobada el ${when(x.approval[0].approved_at)} para ${x.approval[0].network} · ID ${x.approval[0].remote}`),
      h("div.actions", p.permalink && h("a.btn", { href: p.permalink, target: "_blank", rel: "noreferrer" }, icon("external-link"), "Abrir publicación"),
        p.status === "sent" && !p.demo && button("Actualizar métricas", async () => { const m = await api(at(`/posts/${id}/metrics`), {}); toast(m.views != null ? count(m.views) + " vistas" : "Métricas actualizadas"); }, { iconName: "refresh-cw" }),
        ["draft", "review"].includes(p.status) && button("Descartar", async () => { if (await confirm("Descartar versión", "Se borra este texto. El video se conserva.", "Descartar", "danger")) await act(() => run("/posts/" + id, undefined, "DELETE"))(); }, { kind: "danger" }),
        h("a.btn", { href: "#studio/" + p.video, onclick: () => d.close() }, icon("clapperboard"), "Abrir en Estudio"),
        sendable(p) && button(p.status === "failed" ? "Reintentar" : "Revisar y publicar", () => { d.close(); send([p]); }, { kind: "primary", iconName: "send" })));
  }, (e) => fill(body, note("error", e.message)));
}
