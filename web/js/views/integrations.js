import { S, ago, api, at, when } from "../api.js";
import { button, check, confirm, copy, dialog, empty, field, fill, form, h, icon, input, note, skeleton } from "../ui.js";

const ACTIONS = { "sistema.crear": "Creó el sistema", "sistema.editar": "Editó el sistema", "aplicacion.configurar": "Configuró una aplicación", "cuenta.vincular": "Vinculó una cuenta", "cuenta.desvincular": "Desvinculó una cuenta", "cuenta.autorizar_agente": "Autorizó envíos de asistentes", "version.crear": "Creó un texto", "version.editar": "Editó un texto", "version.descartar": "Descartó un texto", "aprobacion.conceder": "Aprobó", "aprobacion.retirar": "Retiró una aprobación", "envio.solicitar": "Pidió publicar", "envio.programar": "Programó", "envio.cancelar": "Canceló una programación", "envio.simular": "Simuló un envío", "envio.sent": "Publicada", "envio.processing": "La red aceptó el envío", "envio.inbox": "En bandeja de TikTok", "envio.not_published": "No se publicó", "envio.unknown": "Sin confirmación", "envio.resolver": "Resolvió un envío dudoso", "video.subir": "Subió un archivo", "video.eliminar": "Eliminó un archivo", "mcp.crear": "Creó una credencial", "mcp.revocar": "Revocó una credencial", "mcp.autorizar": "Conectó un asistente", "mcp.denegado": "Intento sin permiso", "ia.configurar": "Configuró un proveedor de IA", "ia.eliminar": "Eliminó un proveedor de IA" };

export function render(root) {
  const body = h("div", skeleton(3));
  fill(root, h("header.page", h("div", h("h1", "Integraciones y MCP"), h("p", `Conecta asistentes a ${S.state.name}. Ven solo este sistema y nunca pueden aprobar.`)), button("Nueva credencial", () => create(load), { kind: "primary", iconName: "key-round" })), body);
  const load = () => Promise.all([api(at("/keys")), api(at("/audit"))]).then(([keys, log]) => draw(body, keys, log, load), (e) => fill(body, note("error", e.message)));
  load();
}
export function update() {}

const snippet = (text) => h("div.code", h("pre", text), button("", () => copy(text), { iconName: "copy", title: "Copiar", kind: "ghost square" }));
const claude = (key) => `claude mcp add --transport http --scope user publicadorx-${S.state.name.toLowerCase().replace(/[^a-z0-9]+/g, "-")} ${S.info.base_url}/mcp --header "Authorization: Bearer ${key}"`;

function draw(body, keys, log, load) {
  fill(body, h("section.panel", h("h2", "Credenciales"), keys.length ? keys.map((k) => h("article.account", { class: k.revoked_at ? "off" : "" }, icon(k.kind === "oauth" ? "plug" : "key-round"), h("div", h("strong", k.name), h("small", k.revoked_at ? "Revocada " + ago(k.revoked_at) : k.last_used ? "Último uso " + ago(k.last_used) : "Sin usar"), h("div.chips", k.scopes.map((s) => h("span.tag", { title: S.info.scopes[s] }, s)))),
    !k.revoked_at && button("Revocar", async () => { if (await confirm("Revocar " + k.name, "Deja de funcionar al instante.", "Revocar", "danger")) { await api(at("/keys/" + k.id), undefined, "DELETE"); await load(); } }, { kind: "danger" })))
    : empty("key-round", "Ningún asistente conectado", "Crea una credencial para Claude Code o conecta ChatGPT desde tu servidor.")),
    h("section.panel", h("h2", "Claude Code"), h("ol.guide", h("li", "Crea una credencial y copia el comando que aparece."), h("li", "Ejecútalo en el equipo donde usas Claude Code."), h("li", "Comprueba la conexión con ", h("code", "/mcp"), " y pide, por ejemplo: «Mira el último video y propón textos para cada red»."))),
    h("section.panel", h("h2", "ChatGPT y otros asistentes remotos"), S.info.public ? [h("ol.guide", h("li", "En ChatGPT activa el modo desarrollador (Configuración → Aplicaciones y conectores → Avanzado)."), h("li", "Crea un conector con esta dirección y autenticación OAuth:"), h("li", "Inicia sesión aquí, elige el sistema y los permisos."))  , snippet(S.info.base_url + "/mcp")] : note("info", "ChatGPT no puede llegar a un estudio en tu equipo. Necesita un servidor propio con dominio y HTTPS. La guía está en DEPLOYMENT.md; al definir PX_PUBLIC_URL esta sección mostrará los pasos.")),
    h("section.panel", h("h2", "Registro de actividad"), log.length ? h("div.scroll.log", h("table", h("thead", h("tr", ["Fecha", "Quién", "Acción", "Detalle"].map((t) => h("th", t)))), h("tbody", log.map((a) => h("tr", h("td", when(a.at)), h("td", a.actor === "owner" ? "Tú" : a.actor), h("td", ACTIONS[a.action] || a.action.replace(/^mcp\./, "MCP: ")), h("td", [a.target, a.detail].filter(Boolean).join(" · "))))))) : h("p.muted", "Sin actividad.")));
}

function create(load) {
  const name = input({ value: "Claude Code", required: true, maxlength: 60 });
  const boxes = Object.entries(S.info.scopes).map(([k, label]) => [k, check(label, true)]);
  const body = h("div");
  const d = dialog("Nueva credencial", body);
  fill(body, form([field("Nombre", name, { hint: "Para reconocerla en el registro." }), h("fieldset", h("legend", "Permisos"), boxes.map((b) => b[1]))], async () => {
    const r = await api(at("/keys"), { name: name.value, scopes: boxes.filter((b) => b[1].input.checked).map((b) => b[0]) });
    await load();
    fill(body, note("warning", "Copia esto ahora: la clave no se vuelve a mostrar."), h("h3", "Clave"), snippet(r.key), h("h3", "Comando para Claude Code"), snippet(claude(r.key)), h("div.actions", button("Listo", () => d.close(), { kind: "primary" })));
  }, "Crear"));
}
