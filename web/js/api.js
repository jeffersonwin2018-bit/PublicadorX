import { toast } from "./ui.js";

export const S = { brands: [], brand: null, state: null, info: {} };

export async function api(path, body, method = body === undefined ? "GET" : "POST") {
  const options = { method, headers: {} };
  if (method !== "GET") options.headers["X-PX"] = "studio";
  if (body instanceof FormData) options.body = body;
  else if (body !== undefined && body !== null) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let r;
  try {
    r = await fetch(path, options);
  } catch {
    throw new Error("No hay conexión con el estudio. Comprueba que el servidor esté en marcha.");
  }
  return answer(r.status, await r.text());
}

function answer(status, raw) {
  let data;
  try {
    data = JSON.parse(raw);
  } catch {
    data = null;
  }
  if (status === 401 && S.logged) {
    S.logged = false;
    dispatchEvent(new Event("px-logout"));
  }
  if (status >= 400) {
    let detail = data?.detail;
    if (Array.isArray(detail)) detail = "Revisa los datos: " + detail.map((d) => d.loc?.at(-1)).join(", ") + ".";
    const error = new Error(detail || `El servidor respondió con un error (${status}).`);
    error.status = status;
    throw error;
  }
  return data;
}

export const at = (path, brand = S.brand) => `/api/${brand}${path}`;

export function upload(file, progress, folder = "") {
  return new Promise((resolve, reject) => {
    if (file.size > S.info.max_upload) return reject(new Error(`${file.name} supera el máximo de ${Math.round(S.info.max_upload / 1048576)} MiB.`));
    const x = new XMLHttpRequest();
    x.open("POST", at("/videos") + (folder ? "?folder=" + encodeURIComponent(folder) : ""));
    x.setRequestHeader("X-PX", "studio");
    x.upload.onprogress = (e) => progress(e.loaded / e.total);
    x.onload = () => {
      try {
        resolve(answer(x.status, x.responseText));
      } catch (e) {
        reject(e);
      }
    };
    x.onerror = () => reject(new Error("Se interrumpió la carga. Vuelve a intentarlo."));
    const body = new FormData();
    body.append("file", file);
    x.send(body);
  });
}

export async function loadBrands() {
  S.info = await api("/api/brands");
  S.brands = S.info.brands;
  const wanted = Number(localStorage.getItem("px-brand"));
  if (!S.brands.some((b) => b.id === S.brand)) S.brand = S.brands.find((b) => b.id === wanted)?.id ?? S.brands[0]?.id ?? null;
}

let last = "";
/** Devuelve true si algo cambió desde la última lectura. */
export async function refresh() {
  if (!S.brand) return false;
  const brand = S.brand;
  const state = await api(at("/state"));
  if (brand !== S.brand) return false;
  const text = JSON.stringify(state);
  const changed = text !== last;
  last = text;
  S.state = state;
  return changed;
}

export async function run(path, body, method, message) {
  const r = await api(at(path), body, method);
  if (message) toast(message);
  dispatchEvent(new Event("px-refresh"));
  return r;
}

// ------------------------------------------------------------ fechas del sistema
export const zone = () => S.state?.profile.timezone || undefined;
export const when = (t, options = { dateStyle: "medium", timeStyle: "short" }) => (t ? new Intl.DateTimeFormat("es", { ...options, timeZone: zone() }).format(t * 1000) : "—");
/** «AAAA-MM-DDTHH:MM» en la zona del sistema, el formato de datetime-local y del servidor. */
export function local(t = Date.now() / 1000) {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: zone(), year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(t * 1000).map((x) => [x.type, x.value]));
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
}
export function ago(t) {
  const s = t - Date.now() / 1000;
  const f = new Intl.RelativeTimeFormat("es", { numeric: "auto" });
  for (const [unit, size] of [["day", 86400], ["hour", 3600], ["minute", 60]]) if (Math.abs(s) >= size) return f.format(Math.round(s / size), unit);
  return "ahora";
}
