import { S, api, at, loadBrands, refresh, run } from "../api.js";
import { area, button, confirm, dialog, field, fill, form, h, icon, input, note, toast, toggle } from "../ui.js";
import { avatar, openBrand } from "../main.js";

export function render(root, [id]) {
  if (!id) loadBrands().then(() => location.hash === "#systems" && list(root), () => {});
  if (id) return Number(id) === S.brand ? edit(root) : openBrand(Number(id), "systems/" + id);
  list(root);
}

function list(root) {
  fill(root, h("header.page", h("div", h("h1", "Mis sistemas"), h("p", "Cada sistema es un espacio aislado: videos, textos, cuentas, permisos y resultados propios.")), button("Crear sistema", create, { kind: "primary", iconName: "plus" })),
    h("div.systems", S.brands.map((b) => h("article.panel.system", { style: { "--c": b.color } }, h("div.row", avatar(b), h("div", h("h2", b.name), h("p.muted", b.purpose || "Sin objetivo definido"))),
      h("dl.stats", [["Cuentas", b.linked], ["Por aprobar", b.review], ["Programadas", b.scheduled]].map(([k, v]) => h("div", h("dd", v), h("dt", k)))),
      h("div.actions", button("Configurar", () => openBrand(b.id, "systems/" + b.id)), button(b.id === S.brand ? "Abierto" : "Abrir", () => openBrand(b.id, "home"), { kind: "primary", disabled: b.id === S.brand }))))),
    S.info.archived.length > 0 && h("details.panel", h("summary", `${S.info.archived.length} archivados`), S.info.archived.map((b) => h("div.row", b.name, button("Restaurar", async () => { await api(at("/archive", b.id), { archived: false }); await loadBrands(); list(root); })))));
}

export function create() {
  const name = input({ required: true, maxlength: 60 });
  const purpose = input({ maxlength: 160, placeholder: "Por ejemplo: captar clientes para el curso" });
  const d = dialog("Crear sistema", form([field("Nombre", name), field("Objetivo", purpose)], async () => {
    const id = await api("/api/brands", { name: name.value, purpose: purpose.value });
    d.close();
    await openBrand(id, "systems/" + id);
  }, "Crear"));
}

const TEXTS = [
  ["description", "Descripción", "Qué hace la marca, en dos o tres frases."], ["goals", "Objetivos", "Qué debe conseguir el contenido."], ["audience", "Público objetivo", "A quién le hablas, qué problema tiene y qué sabe ya."],
  ["personality", "Personalidad", ""], ["tone", "Tono", ""], ["instructions", "Instrucciones para la IA", "Reglas que se aplican a todos los textos."], ["preferences", "Preferencias de redacción", "Emojis, tuteo, longitud, signos."],
];
const LISTS = [["products", "Productos y servicios", "Uno por línea. Solo lo que figure aquí o en el video se menciona como dato."], ["links", "Enlaces", "Uno por línea."], ["ctas", "Llamadas a la acción", "Una por línea."], ["hashtags", "Hashtags habituales", "Uno por línea."], ["banned", "Palabras vetadas", "Una por línea. Recibes un aviso si aparecen."]];

function edit(root) {
  const { name, purpose, profile: p, automation: a } = S.state;
  const f = { name: input({ value: name, required: true, maxlength: 60 }), purpose: input({ value: purpose, maxlength: 160 }), color: input({ type: "color", value: p.color || "#6d5dfc" }), country: input({ value: p.country || "" }), language: input({ value: p.language || "", placeholder: "es" }), timezone: input({ value: p.timezone || "", list: "zones" }) };
  for (const [k] of TEXTS) f[k] = area({ rows: k === "instructions" ? 5 : 2 }, p[k] || "");
  for (const [k] of LISTS) f[k] = area({ rows: 3 }, (p[k] || []).join("\n"));
  const templates = Object.fromEntries(S.info.main_networks.map((n) => [n, area({ rows: 2, placeholder: "Estructura o cierre fijo para " + n }, p.templates?.[n] || "")]));
  const auto = {
    analyze_on_upload: toggle("Preparar cada video al subirlo", a.analyze_on_upload, null, "Mide, transcribe y analiza. Con un proveedor de IA de pago, consume saldo en cada video."),
    make_compatible: toggle("Adaptar el archivo a todas las redes", a.make_compatible, null, "Si hace falta, crea una copia vertical 1080 × 1920 en MP4 con el volumen nivelado. El original se conserva."),
    generate_after_analysis: toggle("Escribir el texto de cada red", a.generate_after_analysis, null, "Un texto distinto por cuenta, pendiente de tu aprobación."),
    collect_metrics: toggle("Leer métricas de lo publicado", a.collect_metrics),
  };
  const delay = input({ type: "number", min: 5, max: 1440, value: a.max_delay_minutes });
  const file = h("input", { type: "file", accept: "image/png,image/jpeg", hidden: true, onchange: async () => {
    const body = new FormData();
    body.append("file", file.files[0]);
    try { await api(at("/logo"), body); await openBrand(S.brand, "systems/" + S.brand); toast("Logotipo actualizado"); } catch (e) { toast(e.message, "error"); }
  } });
  const brand = S.brands.find((b) => b.id === S.brand);
  fill(root, h("header.page", h("div", h("a.back", { href: "#systems" }, icon("chevron-left"), "Mis sistemas"), h("h1", name), h("p", "La IA y tus asistentes reciben esta información antes de escribir.")), button("Archivar", async () => {
    if (S.brands.length < 2) return toast("Es tu único sistema activo.", "warning");
    if (!(await confirm("Archivar " + name, "Se oculta y se revocan sus credenciales MCP. No se borra nada y puedes restaurarlo.", "Archivar", "danger"))) return;
    await api(at("/archive"), { archived: true });
    S.brand = null;
    await loadBrands();
    await openBrand(S.brand, "systems");
  }, { iconName: "archive" })),
    form([
      h("section.panel", h("h2", "Identidad"), h("div.row.start", avatar(brand), button("Cambiar logotipo", () => file.click(), { iconName: "image-up" }), file), h("div.cols", field("Nombre", f.name), field("Objetivo principal", f.purpose), field("Color", f.color, { hint: "Tiñe el estudio para que siempre sepas en qué sistema estás." }), field("País", f.country), field("Idioma", f.language), field("Zona horaria", f.timezone, { hint: "Define las horas del calendario." })), h("datalist", { id: "zones" }, Intl.supportedValuesOf("timeZone").map((z) => h("option", { value: z })))),
      h("section.panel", h("h2", "Voz y público"), TEXTS.map(([k, l, hint]) => field(l, f[k], { hint }))),
      h("section.panel", h("h2", "Material de la marca"), h("div.cols", LISTS.map(([k, l, hint]) => field(l, f[k], { hint })))),
      h("section.panel", h("h2", "Plantillas por red"), h("div.cols", Object.entries(templates).map(([n, el]) => field(n, el)))),
      h("section.panel", h("h2", "Automatización"), Object.values(auto), field("Tolerancia de un envío programado (minutos)", delay, { hint: "Si el servidor estuvo apagado más tiempo, no publica tarde: te avisa." }), note("info", "Ninguna automatización aprueba ni publica por ti.")),
    ], async () => {
      const profile = { ...p, color: f.color.value, country: f.country.value, language: f.language.value, timezone: f.timezone.value.trim(), templates: Object.fromEntries(Object.entries(templates).map(([n, el]) => [n, el.value])) };
      for (const [k] of TEXTS) profile[k] = f[k].value;
      for (const [k] of LISTS) profile[k] = f[k].value.split("\n").map((x) => x.trim()).filter(Boolean);
      await run("", { name: f.name.value, purpose: f.purpose.value, profile, automation: { ...Object.fromEntries(Object.entries(auto).map(([k, el]) => [k, el.input.checked])), max_delay_minutes: Number(delay.value) } }, "PATCH", "Sistema guardado");
      await loadBrands();
      await refresh();
    }, "Guardar cambios"));
}
// El formulario no se redibuja con cada consulta de estado: se perderían los cambios.
export function update() {
  if (location.hash === "#systems") render(document.getElementById("main"), []);
}
