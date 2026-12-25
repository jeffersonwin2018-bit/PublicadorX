import { S, ago, api, at, run, when } from "../api.js";
import { button, check, confirm, count, dialog, field, fill, form, h, icon, input, net, note, select, skeleton, toast } from "../ui.js";

const PROVIDERS = {
  meta: { name: "Meta", networks: ["Facebook", "Instagram"], text: "Una Página de Facebook y el Instagram profesional asociado.", key: "ID de la aplicación", secret: "Clave secreta (App Secret)", site: "developers.facebook.com/apps", metrics: "Leer alcance, guardados y tiempo visto de Instagram (permiso instagram_manage_insights)" },
  youtube: { name: "YouTube", networks: ["YouTube"], text: "Tu canal, mediante una aplicación de Google Cloud.", site: "console.cloud.google.com/auth/clients", metrics: "Leer retención y tiempo medio (permiso yt-analytics.readonly)" },
  tiktok: { name: "TikTok", networks: ["TikTok"], text: "Bandeja de entrada o publicación directa.", key: "Client key", secret: "Client secret", site: "developers.tiktok.com/apps", direct: "Publicación directa (la app necesita video.publish aprobado)", metrics: "Leer vistas e interacciones (permiso video.list)" },
  linkedin: { name: "LinkedIn", networks: ["LinkedIn"], text: "Perfil personal.", key: "Client ID", secret: "Client secret", site: "www.linkedin.com/developers/apps", later: true },
  x: { name: "X", networks: ["X"], text: "La API de X cobra por uso.", key: "Client ID", secret: "Client secret", site: "console.x.com", later: true },
  threads: { name: "Threads", networks: ["Threads"], text: "Solo funciona con el estudio en un servidor con HTTPS.", key: "ID de la aplicación de Threads", secret: "Clave secreta", site: "developers.facebook.com/apps", metrics: "Leer métricas (permiso threads_manage_insights)", later: true },
};
const STATE = { verified: ["Identidad verificada", "success", "shield-check"], linked: ["Sin verificar", "warning", "circle-help"], reauthorize: ["Vuelve a autorizar", "error", "triangle-alert"], error: ["Con errores", "error", "circle-x"], demo: ["Demostración", "neutral", "eye"] };
let shown;

export function render(root, [ticket]) {
  const card = (id) => section(id, PROVIDERS[id]);
  const main = Object.keys(PROVIDERS).filter((k) => !PROVIDERS[k].later);
  const later = Object.keys(PROVIDERS).filter((k) => PROVIDERS[k].later);
  const used = later.some((k) => S.state.clients[k]);
  fill(root, h("header.page", h("div", h("h1", "Cuentas sociales"), h("p", `Solo para ${S.state.name}. Una cuenta aparece como verificada cuando la red confirma su identidad.`)), button("Cuenta de demostración", demo, { iconName: "eye" })),
    location.origin !== S.info.base_url && note("warning", "Para vincular cuentas abre el estudio en ", h("a", { href: S.info.base_url }, S.info.base_url), "."),
    demos(), main.map(card), h("details.more-networks", { open: used }, h("summary", "Más redes"), later.map(card)));
  if (ticket && ticket !== shown) choose((shown = ticket));
}

function demos() {
  const list = S.state.accounts.filter((a) => a.demo);
  return list.length > 0 && h("section.panel", h("h2", "Demostración"), h("p.muted", "Recorren todo el flujo sin enviar nada."), list.map(row));
}

function section(id, p) {
  const client = S.state.clients[id];
  const linked = S.state.accounts.filter((a) => !a.demo && p.networks.includes(a.network));
  return h("section.panel.provider", h("div.row", h("div", h("h2", p.networks.map(net), p.name), h("p.muted", p.text)),
    h("div.actions", button(client ? "Cambiar aplicación" : "Configurar aplicación", () => setup(id, p)), client && button(linked.length ? "Vincular otra" : "Vincular cuenta", () => connect(id), { kind: "primary", iconName: "link" }))),
    linked.map(row), id === "youtube" && linked.length > 0 && agent(linked));
}

function row(a) {
  const [label, kind, i] = STATE[a.status];
  return h("article.account", a.avatar ? h("img", { src: at(`/accounts/${a.id}/avatar`), alt: "" }) : net(a.network), h("div", h("strong", a.label), h("small", [a.network, a.handle && a.handle !== a.label.slice(1) && a.handle, a.followers != null && count(a.followers) + " seguidores", !a.demo && "ID " + a.remote].filter(Boolean).join(" · ")), a.status_detail && h("p.bad", a.status_detail), !a.demo && h("small", a.checked_at && "Comprobada " + ago(a.checked_at), a.expires_at && ` · Permiso hasta ${when(a.expires_at, { dateStyle: "medium" })}`)),
    h("span.status", { class: kind }, icon(i), label),
    h("div.actions", !a.demo && button("Verificar", () => run("/verify/" + a.id, {}, undefined, "Identidad confirmada"), { iconName: "refresh-cw" }), button("", async () => {
      if (await confirm("Desvincular " + a.label, "Se borra el permiso guardado, se retiran sus aprobaciones y se cancelan sus envíos programados. El historial se conserva.", "Desvincular", "danger")) await run("/accounts/" + a.id, undefined, "DELETE", "Cuenta desvinculada");
    }, { iconName: "unlink", title: "Desvincular", kind: "square danger" })));
}

function agent(linked) {
  const ready = linked.some((a) => a.agent);
  return h("div.agent", h("div", h("strong", "Envíos de asistentes de IA"), h("p.muted", ready ? "Este canal autorizó el cliente de agentes. Un asistente puede enviar lo que tú apruebes." : "Google pide un cliente OAuth aparte, marcado para agentes de IA. Mientras no exista, los asistentes no pueden enviar a YouTube; tú sí, desde aquí.")),
    h("div.actions", button("Configurar cliente", () => setup("youtube_agent", { ...PROVIDERS.youtube, name: "YouTube para agentes", metrics: null })), S.state.clients.youtube_agent && button(ready ? "Volver a autorizar" : "Autorizar canal", () => connect("youtube_agent"), { kind: "primary" })));
}

async function connect(id) {
  const url = await api(at("/connect/" + id), {});
  // Ningún destino inesperado: solo páginas https de autorización.
  if (!url.startsWith("https://")) throw new Error("El proveedor devolvió una dirección inválida.");
  location.href = url;
}

function setup(id, p) {
  const google = id.startsWith("youtube");
  const others = S.brands.filter((b) => b.id !== S.brand && b.clients[id]);
  const pub = id === "meta" ? S.info.meta_public : {};
  const key = input({ value: pub.key || "", required: true, spellcheck: "false" });
  const secret = input({ type: "password", required: true, autocomplete: "new-password" });
  const config = input({ value: pub.config_id || "", inputmode: "numeric" });
  const direct = p.direct && check(p.direct, S.state.clients[id]?.direct);
  const metrics = p.metrics && check(p.metrics, S.state.clients[id]?.metrics);
  const file = h("input", { type: "file", accept: ".json,application/json" });
  const source = select(others.map((b) => [b.id, b.name]));
  const done = () => { d.close(); toast("Aplicación guardada y cifrada"); dispatchEvent(new Event("px-refresh")); };
  const redirect = S.info.redirects[id];
  const d = dialog("Aplicación de " + p.name, [
    h("ol.guide", h("li", "Abre ", h("a", { href: "https://" + p.site, target: "_blank", rel: "noreferrer" }, p.site), id === "youtube_agent" ? " y crea un cliente nuevo marcando «Use this client for an AI-powered agent». Esa casilla no se puede cambiar después." : " y entra en tu aplicación."),
      h("li", "Registra esta dirección de retorno: ", h("code", redirect), button("", () => navigator.clipboard.writeText(redirect).then(() => toast("Copiada")), { iconName: "copy", title: "Copiar", kind: "ghost square" }), google && !S.info.public && " (un cliente de escritorio la acepta sin registrarla)."),
      h("li", "Pega aquí las credenciales. Se guardan cifradas y no se vuelven a mostrar.")),
    others.length > 0 && h("div.reuse", h("p", "O usa la misma aplicación de otro sistema. No copia cuentas ni permisos."), h("div.inline", source, button("Reutilizar", async () => { await api(at("/reuse/" + id), { source: Number(source.value) }); done(); }))),
    google && h("div.field", h("label", "Archivo JSON del cliente"), file, button("Importar archivo", async () => {
      if (!file.files[0]) throw new Error("Elige el archivo JSON.");
      const body = new FormData();
      body.append("file", file.files[0]);
      await api(at(`/google-client?agent=${id === "youtube_agent"}&metrics=${!!metrics?.input.checked}`), body);
      done();
    }), h("small", "Bórralo de Descargas después de importarlo.")),
    form([field(google ? "ID de cliente" : p.key, key), field(google ? "Secreto del cliente" : p.secret, secret), id === "meta" && field("ID de configuración", config, { hint: "De Facebook Login for Business." }), direct, metrics], async () => {
      if (google) await api(at("/google-keys"), { client_id: key.value, client_secret: secret.value, agent: id === "youtube_agent", metrics: !!metrics?.input.checked });
      else await api(at(`/social/${id}/client`), { key: key.value, secret: secret.value, config_id: id === "meta" ? config.value : "", direct: !!direct?.input.checked, metrics: !!metrics?.input.checked });
      done();
    }),
  ], { wide: true });
}

function choose(ticket) {
  const body = h("div", skeleton(2));
  const d = dialog("Confirma la cuenta", body, { onclose: () => history.replaceState(null, "", "#accounts") });
  api(at("/selection"), { ticket }).then((groups) => fill(body, h("p", `Elige lo que se vinculará a ${S.state.name}. Comprueba el nombre y el ID.`), groups.map((g, index) => h("div.choice", h("div", g.map((o) => h("div.row", h("span", net(o.network), " ", h("strong", o.label)), h("small", "ID " + o.remote, o.followers != null && ` · ${count(o.followers)} seguidores`)))),
    button(g[0].agent ? "Autorizar para asistentes" : "Vincular", async () => { await run("/selection", { ticket, index }, undefined, "Cuenta vinculada"); d.close(); }, { kind: "primary" })))), (e) => fill(body, note("error", e.message)));
}

function demo() {
  const network = select(S.info.networks.map((n) => [n, n]));
  const label = input({ value: "Demostración", required: true });
  const d = dialog("Cuenta de demostración", form([h("p", "Sirve para probar la aprobación y la programación. Nunca envía nada a una red."), field("Red", network), field("Nombre", label)], async () => { await run("/demo", { network: network.value, label: label.value }, undefined, "Cuenta creada"); d.close(); }, "Crear"));
}
