import { S, ago, at, when } from "../api.js";
import { button, count, h, fill, icon, net, status } from "../ui.js";
import { uploader } from "./studio.js";
import { detail } from "./posts.js";

const row = (p, extra) => h("button.post-row", { type: "button", onclick: () => detail(p.id) }, h("img", { src: at(`/videos/${p.video}/thumb`), alt: "", loading: "lazy" }), net(p.network), h("span", h("strong", p.title || p.description.slice(0, 60)), h("small", extra)), status(p.status));

export function render(root) {
  const { posts, accounts, name, purpose, profile } = S.state;
  const review = posts.filter((p) => p.status === "review");
  const trouble = posts.filter((p) => ["unknown", "failed", "inbox"].includes(p.status));
  const next = posts.filter((p) => p.status === "scheduled").sort((a, b) => a.scheduled_at - b.scheduled_at).slice(0, 5);
  const recent = posts.filter((p) => p.status === "sent").sort((a, b) => b.published_at - a.published_at).slice(0, 5);
  const broken = accounts.filter((a) => ["reauthorize", "error"].includes(a.status));
  const linked = accounts.filter((a) => a.status === "verified");
  const steps = [
    ["Describe la marca", "Público, tono y palabras vetadas orientan cada texto.", "#systems/" + S.brand, !!(profile.audience && profile.tone)],
    ["Vincula tus cuentas", "La identidad se confirma con cada red antes de guardar.", "#accounts", linked.length > 0],
    ["Conecta una IA o tu asistente", "Para analizar videos y proponer textos.", "#ai", S.state.ai_ready],
    ["Sube tu primer video", "Y revisa cómo quedaría en cada red.", "#studio", S.state.videos.length > 0],
  ];
  const pending = steps.filter((s) => !s[3]);
  const attention = [...broken.map((a) => h("a.post-row", { href: "#accounts" }, icon("triangle-alert"), net(a.network), h("span", h("strong", a.label), h("small", a.status_detail || "Necesita una nueva autorización")), h("span.status.error", "Revisar"))), ...trouble.slice(0, 6).map((p) => row(p, p.result)), ...review.slice(0, 6).map((p) => row(p, p.author.startsWith("mcp:") ? "Propuesta de " + p.author.slice(4) : p.author === "ia" ? "Propuesta de IA" : "Lista para revisar"))];
  fill(root, h("header.page", h("div", h("h1", name), h("p", purpose)), button("Nueva publicación", () => (location.hash = "studio"), { kind: "primary", iconName: "plus" })),
    h("div.home", h("div",
      h("section.panel", h("h2", "Necesita tu atención"), attention.length ? attention : h("p.calm", icon("circle-check"), "Nada pendiente por ahora.")),
      h("section.panel", h("h2", "Próximas publicaciones"), next.length ? next.map((p) => row(p, `${when(p.scheduled_at)} · ${ago(p.scheduled_at)}`)) : h("p.muted", "No hay nada programado. ", h("a", { href: "#calendar" }, "Abrir calendario"))),
      recent.length > 0 && h("section.panel", h("h2", "Últimos resultados"), recent.map((p) => row(p, ago(p.published_at))))),
      h("div", pending.length > 0 && h("section.panel.steps", h("h2", "Pon en marcha este sistema"), h("ol", steps.map(([t, d, href, done]) => h("li", { class: done ? "done" : "" }, icon(done ? "circle-check" : "chevron-right"), h("a", { href }, h("strong", t), h("small", d)))))),
        uploader((ids) => ids.length === 1 && (location.hash = "studio/" + ids[0])),
        h("section.panel", h("h2", "Cuentas"), accounts.length ? h("ul.plain", accounts.map((a) => h("li.row", h("span", net(a.network), " ", a.label), h("small.muted", a.demo ? "Demostración" : a.followers != null ? count(a.followers) + " seguidores" : "")))) : h("p.muted", "Sin cuentas vinculadas. ", h("a", { href: "#accounts" }, "Vincular"))))));
}
