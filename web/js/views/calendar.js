import { S, at, local, run, zone } from "../api.js";
import { button, fill, h, icon, net, status, toast } from "../ui.js";
import { detail } from "./posts.js";

// Las fechas se manejan como «AAAA-MM-DD» en la zona del sistema; UTC solo sirve para sumar días.
const utc = (day) => new Date(day + "T00:00:00Z");
const key = (d) => d.toISOString().slice(0, 10);
const plus = (day, n) => { const d = utc(day); d.setUTCDate(d.getUTCDate() + n); return key(d); };
const monday = (day) => plus(day, -((utc(day).getUTCDay() + 6) % 7));
const text = (day, options) => new Intl.DateTimeFormat("es", { ...options, timeZone: "UTC" }).format(utc(day));
let mode = innerWidth < 700 ? "day" : "month", cursor, root;

export function render(el) {
  root = el;
  const today = local().slice(0, 10);
  cursor ||= today;
  const items = S.state.posts.map((p) => ({ p, t: p.scheduled_at || p.published_at })).filter((x) => x.t).map((x) => ({ ...x, at: local(x.t) })).sort((a, b) => a.t - b.t);
  const of = (day) => items.filter((x) => x.at.startsWith(day));
  const step = { month: () => 0, week: () => 7, day: () => 1 }[mode]();
  const move = (n) => { if (mode === "month") { const d = utc(cursor.slice(0, 8) + "01"); d.setUTCMonth(d.getUTCMonth() + n); cursor = key(d); } else cursor = plus(cursor, n * step); render(root); };
  const title = mode === "month" ? text(cursor, { month: "long", year: "numeric" }) : mode === "week" ? `${text(monday(cursor), { day: "numeric", month: "short" })} – ${text(plus(monday(cursor), 6), { day: "numeric", month: "short", year: "numeric" })}` : text(cursor, { weekday: "long", day: "numeric", month: "long" });

  const event = ({ p, at: when }) => {
    const movable = p.status === "scheduled";
    const el = h("button.event", { type: "button", class: p.status, draggable: movable ? "true" : undefined, onclick: (e) => { e.stopPropagation(); detail(p.id); }, title: movable ? "Arrastra para cambiar la fecha" : undefined }, h("time", when.slice(11)), net(p.network), h("span", p.title || p.description.slice(0, 40)));
    el.addEventListener("dragstart", (e) => { e.dataTransfer.setData("text/plain", String(p.id)); e.dataTransfer.effectAllowed = "move"; });
    return el;
  };
  const droppable = (cell, target) => {
    cell.addEventListener("dragover", (e) => { e.preventDefault(); cell.classList.add("over"); });
    cell.addEventListener("dragleave", () => cell.classList.remove("over"));
    cell.addEventListener("drop", async (e) => {
      e.preventDefault();
      cell.classList.remove("over");
      const p = S.state.posts.find((x) => String(x.id) === e.dataTransfer.getData("text/plain"));
      if (!p) return;
      const to = target.length === 10 ? target + local(p.scheduled_at).slice(10) : target;
      if (to === local(p.scheduled_at)) return;
      if (to < local()) return toast("Esa hora ya pasó.", "warning");
      try {
        await run("/schedule", { post: p.id, revision: p.revision, when: to }, undefined, "Reprogramada para " + to.replace("T", " a las "));
      } catch (error) {
        toast(error.message, "error");
      }
    });
    return cell;
  };

  let grid;
  if (mode === "day") {
    const hours = Array.from({ length: 24 }, (_, i) => String(i).padStart(2, "0"));
    grid = h("div.hours", hours.map((hour) => droppable(h("div.hour", h("time", hour + ":00"), h("div", of(cursor).filter((x) => x.at.slice(11, 13) === hour).map(event))), `${cursor}T${hour}:00`)));
  } else {
    const first = mode === "week" ? monday(cursor) : monday(cursor.slice(0, 8) + "01");
    const weeks = mode === "week" ? 1 : Math.ceil((utc(plus(cursor.slice(0, 8) + "01", 31)) - utc(first)) / 604800000);
    const days = Array.from({ length: weeks * 7 }, (_, i) => plus(first, i));
    while (mode === "month" && days.length > 28 && days.at(-7).slice(0, 7) !== cursor.slice(0, 7)) days.length -= 7;
    grid = h("div.month", { class: mode }, days.slice(0, 7).map((d) => h("div.weekday", text(d, { weekday: "short" }))),
      days.map((d) => { const list = of(d); const max = mode === "month" ? 3 : 99; return droppable(h("div.day", { class: `${d === today ? "today" : ""} ${mode === "month" && d.slice(0, 7) !== cursor.slice(0, 7) ? "out" : ""}` }, h("button.num", { type: "button", "aria-label": text(d, { dateStyle: "full" }), onclick: () => { cursor = d; mode = "day"; render(root); } }, Number(d.slice(8))), list.slice(0, max).map(event), list.length > max && h("button.more", { type: "button", onclick: () => { cursor = d; mode = "day"; render(root); } }, `${list.length - max} más`)), d); }));
  }
  const approved = S.state.posts.filter((p) => p.status === "approved");
  fill(root, h("header.page", h("div", h("h1", "Calendario"), h("p", "Hora de " + (zone() || "este equipo") + ". Arrastra una publicación programada para moverla.")), button("Nueva publicación", () => (location.hash = "studio"), { kind: "primary", iconName: "plus" })),
    h("div.cal-bar", h("div.actions", button("", () => move(-1), { iconName: "chevron-left", title: "Anterior", kind: "square" }), button("Hoy", () => { cursor = today; render(root); }), button("", () => move(1), { iconName: "chevron-right", title: "Siguiente", kind: "square" })), h("h2", title), h("div.segmented", [["month", "Mes"], ["week", "Semana"], ["day", "Día"]].map(([k, l]) => h("label", h("input", { type: "radio", name: "cal", checked: mode === k, onchange: () => { mode = k; render(root); } }), l)))),
    grid,
    approved.length > 0 && h("section.panel", h("h2", "Aprobadas sin fecha"), h("div.unplaced", approved.map((p) => h("button.post-row", { type: "button", onclick: () => detail(p.id) }, h("img", { src: at(`/videos/${p.video}/thumb`), alt: "" }), net(p.network), h("span", h("strong", p.title || p.description.slice(0, 60)), h("small", p.label)), status(p.status))))),
    !items.length && h("p.muted.center", icon("calendar-days"), " Todavía no hay publicaciones con fecha."));
}
