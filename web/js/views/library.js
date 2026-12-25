import { S, at, run, when } from "../api.js";
import { button, bytes, confirm, dialog, empty, field, fill, form, h, icon, input, seconds, select, status } from "../ui.js";
import { card, uploaded, uploader } from "./studio.js";

const f = { search: "", kind: "", folder: "", tag: "", use: "" };
let root, adding;

export function render(el) {
  root = el;
  const all = S.state.videos;
  const folders = [...new Set(all.map((v) => v.folder).filter(Boolean))].sort();
  const tags = [...new Set(all.flatMap((v) => v.tags))].sort();
  const grid = h("div.video-grid");
  const pick = (key, label, options) => select([["", label], ...options], f[key], { "aria-label": label, onchange: (e) => { f[key] = e.target.value; draw(); } });
  const total = all.reduce((n, v) => n + (v.size || 0), 0);
  fill(root, h("header.page", h("div", h("h1", "Biblioteca multimedia"), h("p", `${all.length} ${all.length === 1 ? "archivo" : "archivos"} · ${bytes(total)}`)), button("Subir archivos", () => { adding = !adding; render(root); }, { kind: "primary", iconName: "upload" })),
    (adding || !all.length) && uploader((ids) => { adding = false; uploaded(ids); }),
    all.length > 0 && h("div.filters", input({ type: "search", placeholder: "Buscar por nombre o etiqueta", "aria-label": "Buscar", value: f.search, oninput: (e) => { f.search = e.target.value; draw(); } }),
      pick("kind", "Todo tipo", [["video", "Videos"], ["image", "Imágenes"]]), folders.length > 0 && pick("folder", "Todas las carpetas", folders.map((x) => [x, x])), tags.length > 0 && pick("tag", "Todas las etiquetas", tags.map((x) => [x, "#" + x])), pick("use", "Cualquier uso", [["new", "Sin publicar"], ["used", "Publicados"], ["edited", "Versiones preparadas"]])), grid);
  function draw() {
    const used = new Set(S.state.posts.filter((p) => ["sent", "inbox"].includes(p.status)).map((p) => p.video));
    const items = all.filter((v) => `${v.name} ${v.tags.join(" ")}`.toLowerCase().includes(f.search.toLowerCase()) && (!f.kind || v.kind === f.kind) && (!f.folder || v.folder === f.folder) && (!f.tag || v.tags.includes(f.tag)) && (!f.use || (f.use === "used" ? used.has(v.id) : f.use === "new" ? !used.has(v.id) : v.recipe)));
    fill(grid, items.map((v) => card(v, () => open(v))), !items.length && all.length > 0 && empty("search", "Ningún archivo coincide", "Cambia los filtros."));
  }
  draw();
}

function open(v) {
  const name = input({ value: v.name, required: true, maxlength: 200 });
  const folder = input({ value: v.folder, maxlength: 80, placeholder: "Sin carpeta" });
  const tags = input({ value: v.tags.join(", "), placeholder: "separadas por comas" });
  const posts = S.state.posts.filter((p) => p.video === v.id);
  const media = v.kind === "video" ? h("video", { src: at("/videos/" + v.id), controls: true, playsinline: true, poster: at(`/videos/${v.id}/thumb`) }) : h("img", { src: at("/videos/" + v.id), alt: v.name });
  const d = dialog(v.kind === "video" ? "Video" : "Imagen", h("div.asset", h("div.asset-media", media), h("div",
    form([field("Nombre", name), field("Carpeta", folder), field("Etiquetas", tags)], async () => { await run("/videos/" + v.id, { name: name.value, folder: folder.value, tags: tags.value.split(",") }, "PATCH", "Guardado"); d.close(); }),
    h("dl", [["Medidas", `${v.width} × ${v.height}`], v.kind === "video" && ["Duración", seconds(v.duration)], ["Tamaño", bytes(v.size || 0)], v.info.vcodec && ["Formato", `${v.info.container.toUpperCase()} · ${v.info.vcodec} · ${v.info.acodec || "sin audio"}`], ["Subido", when(v.created_at)]].filter(Boolean).map(([k, x]) => [h("dt", k), h("dd", x)])),
    posts.length > 0 && h("div", h("h3", "Uso"), posts.map((p) => h("div.row", h("span", p.network, " · ", p.label), status(p.status)))),
    h("div.actions", button("Eliminar", async () => { if (await confirm("Eliminar archivo", "Se borra del disco junto con sus borradores. Los archivos con historial de publicación no se pueden eliminar.", "Eliminar", "danger")) { await run("/videos/" + v.id, undefined, "DELETE", "Archivo eliminado"); d.close(); } }, { kind: "danger", iconName: "trash-2" }),
      h("a.btn", { href: at(`/videos/${v.id}?download=true`), download: "" }, icon("download"), "Descargar"), v.kind === "video" && h("a.btn.primary", { href: "#studio/" + v.id, onclick: () => d.close() }, icon("clapperboard"), "Abrir en Estudio")))), { wide: true });
}
