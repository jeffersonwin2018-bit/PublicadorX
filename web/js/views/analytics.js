import { api, at, when } from "../api.js";
import { count, empty, fill, h, icon, net, note, select, skeleton, tip } from "../ui.js";

let days = 90;
const LABELS = { views: "Vistas", likes: "Me gusta", comments: "Comentarios", shares: "Compartidos", saves: "Guardados", reach: "Alcance" };

export function render(root) {
  const body = h("div.analytics", skeleton(3));
  fill(root, h("header.page", h("div", h("h1", "Analíticas"), h("p", "Solo cifras entregadas por cada red. Un guion significa que no la proporciona o aún no se ha leído.")), select([[30, "Últimos 30 días"], [90, "Últimos 90 días"], [365, "Último año"]], days, { "aria-label": "Periodo", onchange: (e) => { days = Number(e.target.value); render(root); } })), body);
  api(at("/insights?days=" + days)).then((r) => draw(body, r), (e) => fill(body, note("error", e.message)));
}
// La vista consulta su propio resumen; no hace falta redibujarla con cada cambio de estado.
export function update() {}

function draw(body, r) {
  if (!r.posts.length) return fill(body, empty("chart-column", "Todavía no hay publicaciones reales", "Las métricas se leen a la hora, a las 6 horas y a los 1, 3, 7 y 30 días de publicar."));
  fill(body, h("div.tiles", Object.entries(LABELS).map(([k, label]) => h("div.tile", h("small", label), h("strong", count(r.totals[k]))))), h("p.muted", h("span.tag.real", "Dato real"), ` Última lectura de ${r.measured} de ${r.posts.length} publicaciones.`),
    r.readings.length > 1 && h("section.panel", h("h2", "Vistas acumuladas por día de lectura"), h("p.muted", "Suma de las publicaciones leídas ese día. Los días con menos lecturas muestran menos."), bars(r.readings.map((x) => [x.day.slice(5), x.views, x.day]))),
    h("section.panel", h("h2", "Por red"), h("div.scroll", h("table", h("thead", h("tr", h("th", "Red"), h("th", "Publicaciones"), Object.values(LABELS).map((l) => h("th", l)))), h("tbody", Object.entries(r.networks).map(([n, x]) => h("tr", h("td", net(n), " ", n), h("td", x.posts), Object.keys(LABELS).map((k) => h("td", count(x[k]))))))))),
    h("section.panel", h("h2", "Qué está funcionando"), h("p.muted", h("span.tag", "Recomendación"), ` Compara medianas dentro de cada red, con al menos ${r.minimum} publicaciones por grupo y un día de antigüedad.`),
      h("ul.recs", r.recommendations.map((x) => h("li", icon("target"), h("div", h("strong", x.text), h("small", x.basis))))),
      r.comparisons.map((c) => h("div.compare-chart", h("h3", `${c.network} · ${c.label}`), rows(c.groups.map((g) => [g.value, g.median_views, `${g.count} publicaciones`]))))),
    h("section.panel", h("h2", "Publicaciones"), h("div.scroll", h("table", h("thead", h("tr", ["Publicación", "Red", "Fecha", "Vistas", "Interacción", "Retención", "Tiempo medio"].map((t) => h("th", t)))), h("tbody", [...r.posts].sort((a, b) => (b.views ?? -1) - (a.views ?? -1)).map((p) => h("tr", h("td", p.permalink ? h("a", { href: p.permalink, target: "_blank", rel: "noreferrer" }, p.title || p.description.slice(0, 60)) : p.title || p.description.slice(0, 60)), h("td", net(p.network)), h("td", when(p.published_at, { dateStyle: "medium" })), h("td", count(p.views)), h("td", p.interaction == null ? "—" : p.interaction.toLocaleString("es") + " %"), h("td", p.retention == null ? "—" : Math.round(p.retention) + " %"), h("td", p.avg_watch == null ? "—" : p.avg_watch.toLocaleString("es", { maximumFractionDigits: 1 }) + " s"))))))));
}

function bars(items) {
  const max = Math.max(...items.map((x) => x[1] || 0), 1);
  const shown = items.slice(-45);
  const every = Math.ceil(shown.length / 8);
  return h("div.bars", { role: "img", "aria-label": `Máximo ${count(max)} vistas` }, shown.map(([label, value, title], i) => h("div", tip(h("i", { style: { height: Math.max(1, (100 * (value || 0)) / max) + "%" } }), `${title}: ${count(value)} vistas`), h("small", i % every === 0 ? label : ""))));
}
function rows(items) {
  const max = Math.max(...items.map((x) => x[1]), 1);
  return h("div.hbars", items.map(([label, value, title]) => h("div", h("span", label), h("div", tip(h("i", { style: { width: (100 * value) / max + "%" } }), `${label}: mediana de ${count(value)} vistas · ${title}`)), h("b", count(value)))));
}
