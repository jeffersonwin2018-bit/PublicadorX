// Aprobar, publicar y programar. Siempre se muestran los destinos exactos antes de confirmar.
import { S, api, at, local, when } from "../api.js";
import { button, check, dialog, field, fill, h, icon, input, net, note, status } from "../ui.js";

const APPROVABLE = ["draft", "review"];
export const sendable = (p) => [...APPROVABLE, "approved", "failed"].includes(p.status);

export function send(items, preset = "now") {
  const chosen = new Map(items.filter(sendable).map((p) => [p.id, { ...p }]));
  if (!chosen.size) return;
  const list = [...chosen.values()];
  let mode = preset;
  const start = input({ type: "datetime-local", value: local(Date.now() / 1000 + 3600), min: local() });
  const times = new Map(list.map((p) => [p.id, input({ type: "datetime-local", min: local(), "aria-label": "Hora para " + p.network })]));
  let separate = false;
  const video = S.state.videos.find((v) => v.id === list[0].video);
  const body = h("div.send");
  const d = dialog("Revisa y confirma", body, { wide: true });
  const labels = { approve: "Aprobar sin enviar", now: "Aprobar y publicar ahora", schedule: "Aprobar y programar" };

  function draw() {
    const options = [["now", "Publicar ahora", "send"], ["schedule", "Programar", "calendar-clock"], ["approve", "Solo aprobar", "shield-check"]];
    fill(body,
      h("p", "Archivo: ", h("strong", video?.name || "Video"), ". Apruebas exactamente estos textos, en esta versión, para estas cuentas. Si algo cambia después, la aprobación se retira."),
      h("ul.destinations", list.map((p) => {
        const box = check("", chosen.has(p.id), (on) => { on ? chosen.set(p.id, p) : chosen.delete(p.id); draw(); }, { "aria-label": `Incluir ${p.network} ${p.label}` });
        return h("li", { class: chosen.has(p.id) ? "" : "off" }, box, net(p.network), h("div", h("strong", p.label), p.demo && h("span.tag", "Demostración"),
          h("p", [p.title, p.description].filter(Boolean).join(" — ").slice(0, 220)), p.hashtags && h("small", p.hashtags), detail(p),
          mode === "schedule" && separate && times.get(p.id)), status(p.status));
      })),
      h("div.segmented", { role: "radiogroup", "aria-label": "Qué hacer" }, options.map(([k, label, i]) => h("label", h("input", { type: "radio", name: "mode", checked: mode === k, onchange: () => { mode = k; draw(); } }), icon(i), label))),
      mode === "schedule" && h("div", !separate && field("Fecha y hora", start, { hint: "Hora de " + (S.state.profile.timezone || "este equipo") + "." }),
        list.length > 1 && check("Usar una hora distinta por red", separate, (on) => { separate = on; times.forEach((t) => (t.value ||= start.value)); draw(); })),
      list.some((p) => p.network === "TikTok" && p.options.mode !== "direct") && note("info", "TikTok recibe el video en tu bandeja. Tú pegas el texto y lo publicas desde la app."),
      h("div.actions", button("Volver", () => d.close()), button(chosen.size ? labels[mode] : "Elige un destino", go, { kind: "primary", disabled: !chosen.size })));
  }

  async function go() {
    const results = [];
    for (const p of chosen.values()) {
      try {
        let revision = p.revision;
        if (APPROVABLE.includes(p.status)) revision = (await api(at("/approval"), { post: p.id, revision, approve: true })).revision;
        if (mode === "now") {
          const r = await api(at("/publish"), { post: p.id, revision });
          results.push([p, true, r.status === "simulated" ? "Simulada: no se envió a ninguna red." : "En cola."]);
        } else if (mode === "schedule") {
          const r = await api(at("/schedule"), { post: p.id, revision, when: separate ? times.get(p.id).value : start.value });
          results.push([p, true, "Programada para " + when(r.scheduled_at) + "."]);
        } else results.push([p, true, "Aprobada."]);
      } catch (e) {
        results.push([p, false, e.message]);
      }
    }
    dispatchEvent(new Event("px-refresh"));
    fill(body, h("ul.destinations", results.map(([p, ok, text]) => h("li", icon(ok ? "circle-check" : "circle-x"), net(p.network), h("div", h("strong", p.label), h("p", { class: ok ? "" : "bad" }, text))))),
      mode === "now" && results.some((r) => r[1]) && h("p.muted", "«En cola» no significa publicado. El resultado real de cada red aparece en Publicaciones."),
      h("div.actions", h("a.btn", { href: "#posts", onclick: () => d.close() }, "Ver publicaciones"), button("Listo", () => d.close(), { kind: "primary" })));
  }
  draw();
}

const PRIVACY = { public: "Pública", unlisted: "No listada", private: "Privada", PUBLIC_TO_EVERYONE: "Todo el mundo", MUTUAL_FOLLOW_FRIENDS: "Amigos", FOLLOWER_OF_CREATOR: "Seguidores", SELF_ONLY: "Solo yo" };
export { PRIVACY };
function detail(p) {
  const o = p.options;
  const parts = [o.mode === "inbox" && "A tu bandeja", o.mode === "direct" && "Publicación directa", o.privacy && "Visibilidad: " + PRIVACY[o.privacy], o.made_for_kids && "Contenido para niños", o.ai_generated && "Contenido generado con IA", o.cover !== undefined && `Portada: segundo ${o.cover}`].filter(Boolean);
  return parts.length ? h("small", parts.join(" · ")) : null;
}
