import { S, api, when } from "../api.js";
import { button, bytes, field, fill, form, h, icon, input, note, skeleton, toast } from "../ui.js";

export function render(root) {
  const current = input({ type: "password", required: true, autocomplete: "current-password" });
  const next = input({ type: "password", required: true, minlength: 12, autocomplete: "new-password" });
  const store = h("section.panel", skeleton(2));
  const theme = localStorage.getItem("px-theme") || "";
  const pick = (v) => { v ? localStorage.setItem("px-theme", v) : localStorage.removeItem("px-theme"); v ? (document.documentElement.dataset.theme = v) : delete document.documentElement.dataset.theme; };
  fill(root, h("header.page", h("div", h("h1", "Configuración"), h("p", "Afecta a todo el estudio, no solo a un sistema."))),
    h("section.panel", h("h2", "Apariencia"), h("div.segmented", [["", "Automático", "monitor"], ["light", "Claro", "sun"], ["dark", "Oscuro", "moon"]].map(([v, l, i]) => h("label", h("input", { type: "radio", name: "theme", checked: theme === v, onchange: () => pick(v) }), icon(i), l)))),
    h("section.panel", h("h2", "Zona horaria"), h("p", `${S.state.name} usa `, h("strong", S.state.profile.timezone || "la del equipo"), ". Cada sistema tiene la suya. ", h("a", { href: "#systems/" + S.brand }, "Cambiar"))),
    h("section.panel", h("h2", "Contraseña"), form([field("Contraseña actual", current), field("Contraseña nueva", next, { hint: "Mínimo 12 caracteres. Cierra las demás sesiones." })], async (f) => { await api("/api/password", { current: current.value, new: next.value }); f.reset(); toast("Contraseña cambiada"); }, "Cambiar")),
    store,
    h("section.panel", h("h2", "Acerca de"), h("p.muted", `PublicadorX ${S.info.version} · ${S.info.base_url}`)));
  const load = () => api("/api/system/backups").then((r) => fill(store, h("div.row", h("div", h("h2", "Almacenamiento y copias"), h("p.muted", `${bytes(r.library)} en la biblioteca · ${bytes(r.free)} libres en el disco`)), button("Crear copia ahora", async () => { await api("/api/system/backups", {}); toast("Copia creada"); await load(); }, { iconName: "database" })),
    note("info", "Se crea una copia diaria de la base. No incluye los videos ni la clave maestra: guarda aparte la carpeta ", h("code", r.root), " completa. Sin master.key no se pueden leer los permisos."),
    h("ul.plain", r.backups.slice(0, 8).map((b) => h("li.row", h("span", when(b.at)), h("a", { href: "/api/system/backups/" + encodeURIComponent(b.name), download: b.name }, `Descargar (${bytes(b.size)})`))))), (e) => fill(store, note("error", e.message)));
  load();
}
export function update() {}
