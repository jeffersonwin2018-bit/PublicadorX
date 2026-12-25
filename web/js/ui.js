// Piezas de interfaz. Todo el texto entra como nodo de texto: nunca se interpreta como HTML.

export function h(spec, attrs, ...children) {
  if (attrs instanceof Node || Array.isArray(attrs) || typeof attrs !== "object" || attrs === null) {
    children.unshift(attrs);
    attrs = {};
  }
  const [tag, ...classes] = spec.split(".");
  const el = document.createElement(tag || "div");
  if (classes.length) el.className = classes.join(" ");
  for (const [key, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "style") for (const [k, v] of Object.entries(value)) el.style.setProperty(k, v);
    else if (key === "class") el.classList.add(...value.split(" ").filter(Boolean));
    else if (["value", "checked", "disabled", "selected", "muted", "indeterminate"].includes(key)) el[key] = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  add(el, children);
  return el;
}

function add(el, children) {
  for (const c of children.flat(Infinity)) if (c || c === 0) el.append(c);
}

export function fill(el, ...children) {
  el.replaceChildren();
  add(el, children);
  return el;
}

const SVG = "http://www.w3.org/2000/svg";
export function icon(name, label) {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("class", "icon");
  if (label) {
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", label);
  } else svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(SVG, "use");
  use.setAttribute("href", `/web/icons.svg#${name}`);
  svg.append(use);
  return svg;
}
export const net = (network) => h("span.net", { class: "net-" + network.toLowerCase(), title: network }, icon("net-" + network.toLowerCase(), network));

export function button(label, onclick, { kind = "", iconName, title, disabled, type = "button" } = {}) {
  const el = h("button.btn", { type, class: kind, title, "aria-label": label ? undefined : title, disabled }, iconName && icon(iconName), label && h("span", label));
  if (onclick)
    el.addEventListener("click", async (e) => {
      const result = onclick(e);
      if (!(result instanceof Promise)) return;
      el.classList.add("busy");
      el.disabled = true;
      try {
        await result;
      } catch (error) {
        toast(error.message, "error");
      } finally {
        el.classList.remove("busy");
        el.disabled = false;
      }
    });
  return el;
}

export function toast(message, kind = "success") {
  const icons = { success: "circle-check", error: "circle-x", warning: "triangle-alert" };
  const el = h("div.toast", { class: kind }, icon(icons[kind]), h("span", message), h("button", { type: "button", "aria-label": "Cerrar", onclick: () => el.remove() }, icon("x")));
  document.getElementById("toasts").append(el);
  setTimeout(() => el.remove(), kind === "error" ? 9000 : 4500);
}

export function dialog(title, body, { wide, onclose } = {}) {
  const el = h("dialog", { class: wide ? "wide" : "" });
  const close = () => el.close();
  fill(el, h("header", h("h2", title), h("button.btn.ghost.square", { type: "button", "aria-label": "Cerrar", onclick: close }, icon("x"))), h("div.dialog-body", body));
  el.addEventListener("close", () => {
    el.remove();
    onclose?.();
  });
  el.addEventListener("pointerdown", (e) => {
    if (e.target === el) close();
  });
  document.body.append(el);
  el.showModal();
  return { el, close };
}

export function confirm(title, text, action, kind = "primary") {
  return new Promise((resolve) => {
    let answer = false;
    const d = dialog(title, [h("p", text), h("div.actions", button("Cancelar", () => d.close()), button(action, () => {
      answer = true;
      d.close();
    }, { kind }))], { onclose: () => resolve(answer) });
  });
}

let ids = 0;
export function field(label, input, { hint, counter } = {}) {
  input.id ||= "f" + ++ids;
  const note = hint && h("small", { id: input.id + "-n" }, hint);
  if (note) input.setAttribute("aria-describedby", note.id);
  return h("div.field", h("label", { for: input.id }, label, counter), input, note);
}
export const input = (attrs = {}) => h("input", { type: "text", autocomplete: "off", ...attrs });
export const area = (attrs = {}, value = "") => h("textarea", { rows: 3, ...attrs, value });
export function select(options, value, attrs = {}) {
  const el = h("select", attrs, options.map(([v, label]) => h("option", { value: v }, label)));
  if (value !== undefined && value !== null) el.value = value;
  return el;
}
export function toggle(label, checked, onchange, hint) {
  const box = h("input", { type: "checkbox", role: "switch", checked, onchange: (e) => onchange?.(e.target.checked) });
  const el = h("label.toggle", box, h("span.track"), h("span.toggle-text", label, hint && h("small", hint)));
  el.input = box;
  return el;
}
export function check(label, checked, onchange, attrs = {}) {
  const box = h("input", { type: "checkbox", checked, onchange: (e) => onchange?.(e.target.checked), ...attrs });
  const el = h("label.check", box, h("span", label));
  el.input = box;
  return el;
}

export function form(fields, submit, label = "Guardar", extra) {
  const send = button(label, null, { kind: "primary", type: "submit" });
  const el = h("form", { novalidate: false }, fields, h("div.actions", extra, send));
  el.addEventListener("submit", async (e) => {
    e.preventDefault();
    send.disabled = true;
    send.classList.add("busy");
    try {
      await submit(el);
    } catch (error) {
      toast(error.message, "error");
    } finally {
      send.disabled = false;
      send.classList.remove("busy");
    }
  });
  return el;
}

export function menu(trigger, items) {
  const list = h("div.menu", { popover: "auto", role: "menu" }, items.filter(Boolean).map(({ label, iconName, run, danger }) =>
    h("button", { type: "button", role: "menuitem", class: danger ? "danger" : "", onclick: async () => {
      list.hidePopover();
      try {
        await run();
      } catch (e) {
        toast(e.message, "error");
      }
    } }, iconName && icon(iconName), label)));
  trigger.addEventListener("click", (e) => {
    e.stopPropagation();
    document.body.append(list);
    list.showPopover();
    const r = trigger.getBoundingClientRect();
    const box = list.getBoundingClientRect();
    list.style.left = Math.max(8, Math.min(r.left, innerWidth - box.width - 8)) + "px";
    list.style.top = (r.bottom + box.height + 8 > innerHeight ? Math.max(8, r.top - box.height - 6) : r.bottom + 6) + "px";
  });
  list.addEventListener("toggle", (e) => {
    if (e.newState === "closed") list.remove();
  });
  list.addEventListener("keydown", (e) => {
    if (!["ArrowDown", "ArrowUp"].includes(e.key)) return;
    e.preventDefault();
    const all = [...list.children];
    all.at((all.indexOf(document.activeElement) + (e.key === "ArrowDown" ? 1 : -1)) % all.length)?.focus();
  });
  return trigger;
}

export const empty = (iconName, title, text, ...actions) => h("div.empty", icon(iconName), h("h3", title), text && h("p", text), actions.length > 0 && h("div.actions", actions));
export const skeleton = (n = 3) => h("div.skeletons", { "aria-label": "Cargando" }, Array.from({ length: n }, () => h("div.skeleton")));
export const note = (kind, ...content) => h("div.note", { class: kind }, icon({ info: "circle-help", warning: "triangle-alert", error: "circle-x", success: "circle-check" }[kind]), h("div", content));

export const STATUS = {
  draft: ["Borrador", "neutral", "pencil"],
  review: ["Pendiente de aprobación", "warning", "eye"],
  approved: ["Aprobada", "info", "shield-check"],
  scheduled: ["Programada", "info", "calendar-clock"],
  queued: ["En cola", "progress", "clock"],
  sending: ["Enviando", "progress", "upload"],
  processing: ["Procesando", "progress", "refresh-cw"],
  sent: ["Publicada", "success", "circle-check"],
  inbox: ["En bandeja de TikTok", "warning", "inbox"],
  simulated: ["Simulada", "neutral", "circle-check"],
  failed: ["Fallida", "error", "circle-x"],
  unknown: ["Por verificar", "warning", "circle-help"],
};
export function status(name) {
  const [label, kind, iconName] = STATUS[name];
  return h("span.status", { class: kind }, icon(iconName), label);
}

const number = new Intl.NumberFormat("es", { notation: "compact", maximumFractionDigits: 1 });
export const count = (v) => (v === null || v === undefined ? "—" : number.format(v));
export const seconds = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
export const bytes = (b) => (b > 1e9 ? (b / 1e9).toFixed(1) + " GB" : b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.ceil(b / 1e3) + " kB");
export async function copy(text) {
  await navigator.clipboard.writeText(text);
  toast("Copiado");
}

// Un único cuadro flotante para todas las gráficas.
const bubble = h("div.bubble", { hidden: true });
addEventListener("hashchange", () => (bubble.hidden = true));
export function tip(el, text) {
  el.tabIndex = 0;
  const show = () => {
    document.body.append(bubble);
    fill(bubble, text);
    bubble.hidden = false;
    const r = el.getBoundingClientRect();
    bubble.style.left = Math.max(70, Math.min(innerWidth - 70, r.left + r.width / 2)) + "px";
    bubble.style.top = r.top - 8 + "px";
  };
  const hide = () => (bubble.hidden = true);
  el.addEventListener("pointerenter", show);
  el.addEventListener("focus", show);
  el.addEventListener("pointerleave", hide);
  el.addEventListener("blur", hide);
  return el;
}
