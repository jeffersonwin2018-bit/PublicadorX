import { S, api, at, run } from "../api.js";
import { button, confirm, count, dialog, empty, field, fill, form, h, input, note, select, skeleton, toast, toggle } from "../ui.js";

export function render(root) {
  const body = h("div", skeleton(3));
  fill(root, h("header.page", h("div", h("h1", "Inteligencia artificial"), h("p", `Proveedores y análisis de ${S.state.name}. La IA propone; tú apruebas.`)), h("a.btn", { href: "#systems/" + S.brand }, "Editar identidad de marca")), body);
  const load = () => api(at("/ai")).then((r) => draw(body, r, load), (e) => fill(body, note("error", e.message)));
  load();
}
export function update() {}

function draw(body, r, load) {
  const s = r.settings;
  const set = async (data) => { try { await api(at("/ai/settings"), data); toast("Guardado"); dispatchEvent(new Event("px-refresh")); await load(); } catch (e) { toast(e.message, "error"); } };
  const audio = [["off", "No transcribir"], ...["tiny", "base", "small", "medium", "turbo"].map((m) => ["local:" + m, `Local gratis · Whisper ${m}`]), ...r.providers.filter((p) => ["openai", "compatible"].includes(p.kind)).flatMap((p) => ["whisper-1", "gpt-4o-mini-transcribe"].map((m) => [`provider:${p.id}:${m}`, `${p.name} · ${m}`]))];
  if (!audio.some((a) => a[0] === s.transcriber)) audio.push([s.transcriber, s.transcriber]);
  const cost = r.usage.reduce((n, u) => n + (u.cost || 0), 0);
  fill(body,
    h("section.panel", h("div.row", h("div", h("h2", "Redacción y comprensión"), h("p.muted", "Interpreta el video y escribe para cada red.")), button("Añadir proveedor", () => edit(r, null, load), { kind: r.providers.length ? "" : "primary", iconName: "plus" })),
      r.providers.length ? r.providers.map((p) => h("article.account", h("input", { type: "radio", name: "text", checked: s.text === p.id, "aria-label": "Usar " + p.name, onchange: () => set({ text: p.id }) }), h("div", h("strong", p.name), h("small", `${p.model || "Sin modelo"}${p.has_key ? " · clave guardada" : ""}`)), s.text === p.id && h("span.status.success", "En uso"),
        h("div.actions", button("Probar", async () => toast(`Conexión correcta: ${(await api(at(`/ai/providers/${p.id}/models`))).length} modelos disponibles`)), button("Editar", () => edit(r, p, load)), button("", async () => { if (await confirm("Eliminar proveedor", "Se borra su clave de este sistema.", "Eliminar", "danger")) { await run("/ai/providers/" + p.id, undefined, "DELETE"); await load(); } }, { iconName: "trash-2", title: "Eliminar", kind: "square danger" }))))
        : empty("sparkles", "Sin proveedor conectado", "Puedes usar Claude, OpenAI, Gemini o un modelo local con Ollama. Si prefieres no pagar una API, conecta tu asistente por MCP y que redacte él.", h("a.btn", { href: "#integrations" }, "Conectar asistente"))),
    h("section.panel", h("h2", "Análisis del video"), field("Transcripción del audio", select(audio, s.transcriber, { onchange: (e) => set({ transcriber: e.target.value }) }), { hint: r.local.whisper ? "El modo local descarga el modelo la primera vez y no envía tu audio a nadie." : "El modo local necesita instalar requirements-ai.txt en el servidor." }),
      toggle("Leer el texto que aparece en pantalla", s.ocr, (on) => set({ ocr: on }), r.local.ocr ? "Se hace en tu equipo." : "Necesita instalar requirements-ai.txt."), toggle("Enviar fotogramas al proveedor", s.vision, (on) => set({ vision: on }), "Hasta 10 imágenes por video. Sin ellas, la IA solo usa la voz y el texto.")),
    h("section.panel", h("h2", "Uso en los últimos 30 días"), r.usage.length ? [h("div.scroll", h("table", h("thead", h("tr", ["Tarea", "Modelo", "Llamadas", "Tokens de entrada", "Tokens de salida", "Coste estimado"].map((x) => h("th", x)))), h("tbody", r.usage.map((u) => h("tr", h("td", u.task), h("td", u.model), h("td", u.calls), h("td", count(u.input)), h("td", count(u.output)), h("td", u.cost == null ? "Sin tarifa conocida" : "$" + u.cost.toFixed(3))))))), h("p.muted", h("span.tag", "Estimación"), ` $${cost.toFixed(2)} con precios públicos conocidos. La factura real la emite tu proveedor.`)] : h("p.muted", "Sin uso registrado.")));
}

function edit(r, p, load) {
  const kinds = r.kinds;
  const kind = select(Object.entries(kinds).map(([k, v]) => [k, v.name]), p?.kind || "anthropic", { disabled: !!p, onchange: () => sync() });
  const name = input({ value: p?.name || "", placeholder: "Opcional" });
  const base = input({ value: p?.base_url || "", type: "url" });
  const key = input({ type: "password", autocomplete: "new-password", placeholder: p?.has_key ? "Déjala vacía para conservar la actual" : "" });
  const model = input({ value: p?.model || "", spellcheck: "false" });
  const where = field("Dirección del servicio", base);
  const hint = h("small");
  const sync = () => {
    where.hidden = !["compatible", "ollama"].includes(kind.value);
    base.placeholder = kinds[kind.value].base || "https://servicio.example/v1";
    model.placeholder = kind.value === "anthropic" ? "claude-opus-5-6" : "Nombre exacto del modelo";
    model.required = kind.value !== "anthropic";
    hint.textContent = { anthropic: "Vacío usa claude-opus-5-6. Para gastar menos: claude-sonnet-5-6 o claude-haiku-5-5. Claude Opus 5.6 exige que tu organización permita conservar datos 30 días.", ollama: "Gratis y local. Elige un modelo con visión si quieres que vea los fotogramas." }[kind.value] || "Escribe el nombre tal como aparece en la consola de tu proveedor.";
  };
  sync();
  const d = dialog(p ? "Editar proveedor" : "Añadir proveedor", form([field("Servicio", kind), where, field("Clave de API", key, { hint: "Se guarda cifrada en tu servidor y no se vuelve a mostrar." }), field("Modelo", model), hint, field("Nombre visible", name)], async () => {
    await run("/ai/providers", { kind: kind.value, name: name.value, base_url: base.value, key: key.value, model: model.value, provider: p?.id ?? null }, undefined, "Proveedor guardado");
    d.close();
    await load();
  }));
}
