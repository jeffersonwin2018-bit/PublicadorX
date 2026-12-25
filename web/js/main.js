import { S, api, ago, at, loadBrands, refresh } from "./api.js";
import { button, dialog, field, fill, form, h, icon, input, skeleton, toast, toggle } from "./ui.js";
import * as home from "./views/home.js";
import * as systems from "./views/systems.js";
import * as studio from "./views/studio.js";
import * as library from "./views/library.js";
import * as calendar from "./views/calendar.js";
import * as posts from "./views/posts.js";
import * as accounts from "./views/accounts.js";
import * as analytics from "./views/analytics.js";
import * as ai from "./views/ai.js";
import * as integrations from "./views/integrations.js";
import * as settings from "./views/settings.js";

const VIEWS = {
  home: ["Inicio", "house", home],
  studio: ["Estudio", "clapperboard", studio],
  library: ["Biblioteca", "library", library],
  calendar: ["Calendario", "calendar-days", calendar],
  posts: ["Publicaciones", "send", posts],
  analytics: ["Analíticas", "chart-column", analytics],
  accounts: ["Cuentas sociales", "link", accounts],
  systems: ["Mis sistemas", "layers", systems],
  ai: ["Inteligencia artificial", "sparkles", ai],
  integrations: ["Integraciones y MCP", "plug", integrations],
  settings: ["Configuración", "settings", settings],
};
const GROUPS = [["home", "studio", "library", "calendar", "posts", "analytics"], ["accounts", "systems", "ai", "integrations", "settings"]];

const root = document.getElementById("root");
let main, nav, view, timer;

function mark() {
  return h("span.mark", h("i"), h("i"));
}

async function start() {
  // La vuelta de una autorización indica el sistema en la URL.
  const wanted = new URLSearchParams(location.search).get("brand");
  if (wanted) {
    localStorage.setItem("px-brand", wanted);
    S.brand = Number(wanted);
    history.replaceState(null, "", "/" + location.hash);
  }
  let session;
  try {
    session = await api("/session");
  } catch (e) {
    fill(root, h("main.login", h("div.card", h("h1", "PublicadorX"), h("p", e.message), button("Reintentar", () => location.reload(), { kind: "primary" }))));
    return;
  }
  if (!session.logged) return login(session);
  S.logged = true;
  await loadBrands();
  shell();
  await refresh().catch((e) => toast(e.message, "error"));
  adoptZone();
  route();
  poll();
}

function login(session) {
  clearTimeout(timer);
  const password = input({ type: "password", required: true, minlength: 12, autocomplete: session.new ? "new-password" : "current-password", autofocus: true });
  const again = input({ type: "password", required: true, minlength: 12, autocomplete: "new-password" });
  const setup = input({ type: "password", required: true });
  fill(root, h("main.login", h("div.card",
    h("div.logo", mark(), "PublicadorX"),
    h("h1", session.new ? "Crea tu contraseña" : "Entra a tu estudio"),
    session.new && h("p", "Solo existe una cuenta: la tuya. Con ella apruebas todo lo que se publica. No se puede recuperar por correo, así que guárdala."),
    form([
      field("Contraseña", password, { hint: session.new ? "Mínimo 12 caracteres." : undefined }),
      session.new && field("Repite la contraseña", again),
      session.setup && field("Código de instalación", setup, { hint: "El valor de PX_SETUP_TOKEN en tu servidor." }),
    ], async () => {
      if (session.new && password.value !== again.value) throw new Error("Las contraseñas no coinciden.");
      await api("/api/login", { password: password.value, setup: setup.value });
      await start();
    }, session.new ? "Crear y entrar" : "Entrar"))));
  password.focus();
}

function shell() {
  nav = h("nav.side", { "aria-label": "Principal" });
  main = h("main", { id: "main", tabindex: "-1" });
  fill(root, h("a.skip", { href: "#", onclick: (e) => { e.preventDefault(); main.focus(); } }, "Saltar al contenido"), nav, main);
  drawNav();
}

function drawNav() {
  const brand = S.brands.find((b) => b.id === S.brand);
  paint(brand);
  const current = location.hash.slice(1).split("/")[0] || "home";
  const badge = { posts: S.state?.posts.filter((p) => ["review", "unknown", "failed"].includes(p.status)).length, accounts: S.state?.accounts.filter((a) => ["reauthorize", "error"].includes(a.status)).length };
  const link = (key) => h("a", { href: "#" + key, "aria-current": key === current ? "page" : undefined }, icon(VIEWS[key][1]), h("span", VIEWS[key][0]), badge[key] > 0 && h("b.badge", { title: "Necesita tu atención" }, badge[key]));
  fill(nav,
    h("div.top", h("a.logo", { href: "#home" }, mark(), h("span", "PublicadorX")),
      h("button.btn.ghost.square.bell", { type: "button", title: "Avisos", "aria-label": `Avisos, ${S.state?.unread || 0} sin leer`, onclick: notices }, icon("bell"), S.state?.unread > 0 && h("b.dot")),
      h("button.btn.ghost.square.burger", { type: "button", "aria-label": "Menú", onclick: () => nav.classList.toggle("open") }, icon("menu"))),
    brand && h("button.brand-switch", { type: "button", "aria-haspopup": "dialog", onclick: switcher }, avatar(brand), h("span", h("small", "Sistema"), h("strong", brand.name)), icon("chevron-down")),
    h("div.links", GROUPS.map((g, i) => h("div.group", i > 0 && h("small", "Administrar"), g.map(link)))),
    h("div.foot", S.state && !S.state.worker && h("div.offline", icon("triangle-alert"), "La cola de envíos está detenida"),
      h("button", { type: "button", onclick: async () => { await api("/api/logout", {}); location.reload(); } }, icon("log-out"), h("span", "Salir"))));
}

export function avatar(brand) {
  if (brand.logo) return h("img.brand-logo", { src: at("/logo", brand.id), alt: "" });
  return h("span.brand-logo", { style: { "--c": brand.color }, "aria-hidden": "true" }, brand.name[0].toUpperCase());
}

// El color del sistema tiñe la interfaz: siempre se ve desde qué marca se publica.
function paint(brand) {
  const color = brand?.color || "#6d5dfc";
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  const light = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  const s = document.documentElement.style;
  s.setProperty("--brand", color);
  s.setProperty("--on-brand", 1.05 / (light + 0.05) >= 4.5 ? "#fff" : "#0f1216");
}

export async function openBrand(id, hash) {
  S.brand = id;
  S.state = null;
  localStorage.setItem("px-brand", id);
  fill(main, skeleton());
  await loadBrands();
  await refresh();
  await adoptZone();
  if (hash && location.hash !== "#" + hash) location.hash = hash;
  else route();
}

function switcher() {
  const d = dialog("Cambiar de sistema", [
    h("p.muted", "Cada sistema guarda por separado sus videos, textos, cuentas y permisos."),
    h("div.brand-list", S.brands.map((b) => h("button", { type: "button", "aria-pressed": String(b.id === S.brand), onclick: () => {
      d.close();
      const keep = location.hash.slice(1).split("/")[0] || "home";
      openBrand(b.id, keep).catch((e) => toast(e.message, "error"));
    } }, avatar(b), h("span", h("strong", b.name), h("small", b.purpose || "Sin objetivo definido")), b.review > 0 && h("b.badge", { title: "Pendientes de aprobación" }, b.review)))),
    button("Crear otro sistema", () => { d.close(); systems.create(); }, { iconName: "plus" }),
  ]);
}

async function notices() {
  const list = h("div.notices", skeleton(3));
  dialog("Avisos", list);
  const items = await api(at("/notifications"));
  const icons = { success: "circle-check", error: "circle-x", warning: "triangle-alert" };
  fill(list, items.length ? items.map((n) => h("a.notice", { href: "#" + (n.link || "home"), class: (n.seen ? "" : "new ") + n.level, onclick: () => list.closest("dialog").close() }, icon(icons[n.level] || "bell"), h("div", h("strong", n.title), n.body && h("p", n.body), h("small", ago(n.at))))) : h("p.muted", "Aquí verás publicaciones, errores y análisis terminados."));
  await api(at("/notifications"), {});
  update();
}

async function adoptZone() {
  if (S.state && !S.state.profile.timezone) {
    try {
      await api(at("/timezone"), { zone: Intl.DateTimeFormat().resolvedOptions().timeZone });
      await refresh();
    } catch { /* El sistema funciona igual con la zona del equipo. */ }
  }
}

function route() {
  if (!main) return;
  const [name, ...args] = location.hash.slice(1).split("/");
  view?.leave?.();
  nav.classList.remove("open");
  if (name === "autorizar") {
    view = null;
    return consent(args[0]);
  }
  const key = VIEWS[name] ? name : "home";
  document.title = VIEWS[key][0] + " · PublicadorX";
  drawNav();
  if (!S.brand || !S.state) return fill(main, skeleton());
  view = VIEWS[key][2];
  main.className = "view-" + key;
  scrollTo(0, 0);
  try {
    view.render(main, args);
  } catch (e) {
    console.error(e);
    fill(main, h("div.note.error", "No se pudo mostrar esta sección. Recarga la página."));
  }
}

async function update(force) {
  if (!S.logged || !S.brand) return;
  const changed = await refresh();
  if (!changed && !force) return;
  drawNav();
  if (view?.update) return view.update();
  // Sin actualización propia se vuelve a dibujar, salvo que haya algo a medio escribir.
  const busy = document.querySelector("dialog[open]") || (main.contains(document.activeElement) && document.activeElement.matches("input,textarea,select"));
  if (view && !busy) view.render(main, location.hash.slice(1).split("/").slice(1));
}

function poll() {
  clearTimeout(timer);
  const active = S.state?.jobs.length || S.state?.posts.some((p) => ["queued", "sending", "processing"].includes(p.status));
  timer = setTimeout(async () => {
    if (!document.hidden) await update().catch(() => {});
    poll();
  }, active ? 2500 : 15000);
}

async function consent(ticket) {
  fill(main, skeleton(1));
  let r;
  try {
    r = await api("/api/oauth/" + ticket);
  } catch (e) {
    return fill(main, h("div.panel.narrow", h("h1", "Solicitud caducada"), h("p", e.message)));
  }
  let brand = S.brand;
  const chosen = new Set(r.scopes);
  const answerWith = async (allow) => {
    const { redirect } = await api("/api/oauth/" + ticket, { allow, brand, scopes: [...chosen] });
    location.href = redirect;
  };
  fill(main, h("div.panel.narrow.consent", h("h1", `¿Conectar ${r.name}?`),
    h("p", "Volverá a ", h("strong", r.host), ". Autoriza solo si acabas de iniciar tú esta conexión."),
    h("fieldset", h("legend", "Sistema que podrá usar"), S.brands.map((b) => h("label.radio", h("input", { type: "radio", name: "brand", checked: b.id === brand, onchange: () => (brand = b.id) }), avatar(b), b.name))),
    h("fieldset", h("legend", "Permisos"), Object.entries(r.all_scopes).map(([k, label]) => toggle(label, chosen.has(k), (on) => (on ? chosen.add(k) : chosen.delete(k))))),
    h("p.muted", "Nunca podrá aprobar contenido, ver tus contraseñas ni entrar en otro sistema. Puedes retirar el acceso en Integraciones."),
    h("div.actions", button("Rechazar", () => answerWith(false)), button("Permitir", () => answerWith(true), { kind: "primary" }))));
}

addEventListener("hashchange", route);
addEventListener("px-refresh", () => update().then(poll, () => {}));
addEventListener("px-logout", () => {
  document.querySelectorAll("dialog").forEach((d) => d.close());
  toast("Tu sesión terminó. Vuelve a entrar.", "warning");
  start();
});
document.addEventListener("visibilitychange", () => !document.hidden && update().catch(() => {}));
start();


