const $ = (s) => document.querySelector(s);
const esc = (s) =>
  String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const paths = {
  play: "M6 3L21 12 6 21Z",
  upload: "M12 16V3m-6 6 6-6 6 6M3 15v5h18v-5",
  studio: "M3 5h18v15H3zM3 10h18M6 5l3 5m3-5 3 5m3-5 3 5",
  accounts:
    "M15 21v-2a6 5 0 0 0-12 0v2M9 4a4 4 0 1 1-.1 0M16 5q6 3 0 7m1 3q4 1 4 6",
  history: "M3 12a9 9 0 1 0 3-6L3 9m0-6v6h6m3-2v6l4 2",
  mcp: "M3 13h4l3-9 4 16 3-9h4",
  out: "M10 3H3v18h7m-1-9h12m-5-5 5 5-5 5",
  plus: "M5 12h14M12 5v14",
  back: "M20 12H4m7-7-7 7 7 7",
  refresh: "M4 11a8 8 0 0 1 13-5l3 3m0-6v6h-6m6 4a8 8 0 0 1-13 5l-3-3m0 6v-6h6",
};
function icon(n) {
  return `<svg viewBox="0 0 24 24" fill="${n === "play" ? "currentColor" : "none"}" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[n]}"/></svg>`;
}
const networks = {
  Instagram:
    '<g stroke="currentColor" fill="none" stroke-width="2.2"><rect x="2" y="2" width="20" height="20" rx="6"/><circle cx="12" cy="12" r="4.6"/></g><circle cx="18" cy="6.5" r="1.35"/>',
  Facebook:
    '<circle cx="12" cy="12" r="11"/><path fill="white" d="M10 23v-9H7v-4h3V8q0-5 5-5h2v4h-2q-1 0-1 2v1h3l-.6 4H14v9"/>',
  YouTube:
    '<rect x="0" y="4" width="24" height="16" rx="5"/><path fill="white" d="M10 8v8l6-4Z"/>',
  TikTok:
    '<path d="M13 2h4q1 5 6 5v4q-4 0-6-2v7a7 7 0 1 1-8-7v4a3 3 0 1 0 4 3Z"/>',
  X: '<path fill-rule="evenodd" d="M2 2h6l5.3 7L19 2h2.8l-7.2 8.8L23 22h-6.3l-5.6-7.5L5 22H2.2l7.6-9.3ZM6 4l12 16h1L7 4Z"/>',
  LinkedIn:
    '<rect x="1" y="1" width="22" height="22" rx="3"/><path fill="white" d="M5 9h3v10H5zm5 0h3v1q5-4 6 2v7h-3v-6q-1-3-3 0v6h-3Z"/><circle cx="6.5" cy="6" r="1.8" fill="white"/>',
};
const badge = (n) =>
  `<i class="badge ${n}"><svg viewBox="0 0 24 24" fill="currentColor">${networks[n]}</svg></i>`;
const logo = `<div class="logo"><i>${icon("play")}</i><span>Publicador<b>X</b></span></div>`;
const root = $("#root"),
  dialog = $("#dialog");
let timer,
  meta,
  data,
  brand = Number(
    new URLSearchParams(location.search).get("brand") || localStorage.brand,
  ),
  tab,
  video,
  account;
const tabs = {
  studio: "Estudio",
  accounts: "Cuentas",
  history: "Publicaciones",
  mcp: "Conexión MCP",
};
const statuses = {
  draft: "Borrador",
  approved: "Aprobado",
  sending: "Enviando",
  sent: "Enviado",
  inbox: "Enviado a la bandeja",
  simulated: "Simulado",
  unknown: "Por verificar",
};
const pill = (p) =>
  `<span class="pill ${p.status}">${statuses[p.status]}</span>`;
const mode = (a) =>
  a.demo
    ? '<span class="pill">Prueba</span>'
    : a.network === "TikTok"
      ? '<span class="pill real">Bandeja TikTok</span>'
      : '<span class="pill real">Real · Público</span>';
function toast(msg) {
  clearTimeout(timer);
  $("#toast").textContent = msg;
  $("#toast").hidden = false;
  timer = setTimeout(() => ($("#toast").hidden = true), 5000);
}
async function api(url, body) {
  const form = body instanceof FormData;
  const r = await fetch(url, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      "X-PX": "studio",
      ...(!form && body ? { "Content-Type": "application/json" } : {}),
    },
    body: form ? body : JSON.stringify(body),
  });
  if (r.status === 401 && url != "/api/login") location.reload();
  const value = await r.json();
  if (!r.ok)
    throw Error(
      typeof value.detail === "string"
        ? value.detail
        : "Revisa los datos ingresados.",
    );
  return value;
}
const call = (path, body) => api("/api/" + brand + "/" + path, body);
async function run(fn, btn) {
  if (btn) btn.disabled = true;
  try {
    await fn();
  } catch (e) {
    if (dialog.open) dialog.close();
    toast(e.message);
  } finally {
    if (btn) btn.disabled = false;
  }
}
async function start() {
  const s = await api("/session");
  if (s.logged) return load();
  root.innerHTML = `<div class="login"><div>${logo}<form id="login">
 <div><h1>${s.new ? "Crea tu estudio" : "Bienvenido de nuevo"}</h1>
 <p>${s.new ? "Elige una contraseña para proteger Jinfax y Xapiensys. Podrás añadir más sistemas cuando quieras." : "Inicia sesión para gestionar tus publicaciones."}</p></div>
 <label>Contraseña del propietario<input name="password" type="password" required minlength="12" maxlength="256" autocomplete="${s.new ? "new" : "current"}-password" placeholder="Mínimo 12 caracteres"></label>
 <button class="primary">${s.new ? "Crear estudio" : "Iniciar sesión"} →</button></form>
 <small>PublicadorX · Estudio privado</small></div>
 <div class="art"><div class="orbit"><div class="reel">${icon("play")}</div>${["Facebook", "Instagram", "TikTok", "YouTube"].map(badge).join("")}</div>
 <div><h2>Un video, cuatro redes.<br>Tú das el visto bueno.</h2><p>Revisa cada versión antes de publicar.</p></div></div></div>`;
}
let loadId = 0;
async function load(target = brand) {
  const id = ++loadId;
  const list = await api("/api/brands");
  list.brands.sort((a, b) => b.priority - a.priority);
  if (!list.brands.some((b) => b.id === target)) target = list.brands[0].id;
  const state = await api("/api/" + target + "/state");
  if (id !== loadId) return;
  meta = list;
  brand = target;
  localStorage.brand = brand;
  data = state;
  render();
  if (location.hash === "#accounts/setup-meta") {
    history.replaceState(null, "", "/?brand=" + brand + "#accounts");
    if (!list.brands.find((b) => b.id === brand).meta) setupSocial("meta");
  } else if (location.hash.startsWith("#accounts/"))
    await chooseAccounts(location.hash.split("/")[1]);
}
function systems() {
  root.innerHTML = `<section class="systems"><div class="bar">${logo}<button data-do="logout">${icon("out")} Cerrar sesión</button></div>
  <div class="bar"><div><h1>Mis sistemas</h1><p>Elige dónde vas a trabajar. Cada sistema tiene sus cuentas, videos y clave MCP.</p></div>
  <button class="primary" data-do="add">${icon("plus")} Nuevo sistema</button></div>
  <div class="grid">${meta.brands
    .map(
      (
        b,
      ) => `<article class="panel stack"><div class="row end"><span class="icon">${esc(b.name[0].toUpperCase())}</span><span class="pill ${b.linked ? "approved" : ""}">${b.linked ? b.linked + " vinculadas" : "Sin cuentas vinculadas"}</span></div>
  <div class="wrap"><h2>${esc(b.name)}</h2><p>${esc(b.purpose || "Sin objetivo definido")}</p></div>
  <div class="group"><button data-system="${b.id}" data-target="accounts">Cuentas</button><button class="primary" data-system="${b.id}" data-target="studio">Entrar →</button></div></article>`,
    )
    .join("")}</div></section>`;
}
async function enter(target, page) {
  root.inert = true;
  try {
    history.replaceState(null, "", "/?brand=" + target + "#" + page);
    await load(target);
  } finally {
    root.inert = false;
  }
}
function render() {
  if (!location.hash || location.hash === "#systems") return systems();
  const [page, id, acc] = location.hash.slice(1).split("/");
  tab = Object.hasOwn(tabs, page) ? page : "studio";
  video = data.videos.find((v) => v.id === id);
  account = data.accounts.find((a) => a.id === Number(acc)) || data.accounts[0];
  root.innerHTML = `<aside>${logo}<div class="brand"><select id="brand" aria-label="Sistema">${meta.brands.map((b) => `<option value="${b.id}" ${b.id === brand ? "selected" : ""}>${esc(b.name)}</option>`).join("")}</select>
 <button data-do="add" aria-label="Nuevo sistema">${icon("plus")}</button></div>
 <nav><button data-go="systems">${icon("back")}Mis sistemas</button>${Object.entries(
   tabs,
 )
   .map(
     ([k, v]) =>
       `<button class="${tab === k ? "active" : ""}" data-go="${k}">${icon(k)}${v}</button>`,
   )
   .join("")}</nav>
 <button class="out" data-do="logout" aria-label="Salir">${icon("out")}<span>Cerrar sesión</span></button></aside>
 <section class="content"><div class="bar"><div><h1>${video ? "Revisar video" : tabs[tab]}</h1><p>${esc(data.name)} · ${data.purpose ? esc(data.purpose) + " · " : ""}${data.accounts.length} ${data.accounts.length === 1 ? "cuenta" : "cuentas"}</p></div>
 <div class="row"><button data-do="refresh" aria-label="Actualizar">${icon("refresh")}</button>
 ${tab === "studio" ? '<button class="primary" data-do="upload">' + icon("upload") + "Subir video</button>" : ""}</div></div>
 ${{ studio, accounts, history: posts, mcp }[tab]()}</section>
 <input id="file" type="file" accept="video/mp4" hidden>`;
}
function empty(type, title, desc, button) {
  return `<div class="empty"><div class="icon">${icon(type)}</div><div><h2>${title}</h2><p>${desc}</p></div>${button}</div>`;
}
const src = (v) => `/api/${brand}/videos/${v.id}`;
const info = (v) => `${v.width} × ${v.height} · ${Math.ceil(v.duration)} s`;
function studio() {
  if (video) return editor();
  return (
    (!data.accounts.length
      ? `<div class="hero"><div><h2>Prepara tus cuentas</h2><p>Configura tus redes o ensaya con cuentas de prueba.</p></div><button data-go="accounts">Configurar cuentas →</button></div>`
      : "") +
    (data.videos.length
      ? `<div class="grid">${data.videos
          .map(
            (v) =>
              `<button class="panel clip" data-go="studio/${v.id}"><video muted preload="metadata" src="${src(v)}#t=0.01"></video><h3>${esc(v.name)}</h3><small>${info(v)}</small><div class="row">${
                data.posts
                  .filter((p) => p.video === v.id)
                  .map((p) => pill(p))
                  .join("") || "Sin versiones"
              }</div></button>`,
          )
          .join("")}</div>`
      : empty(
          "studio",
          "Sube tu primer reel",
          "MP4 con video H.264 · Hasta 250 MiB",
          '<button data-do="upload">Elegir archivo</button>',
        ))
  );
}
const providers = {
  meta: {
    name: "Meta Business",
    networks: ["Facebook", "Instagram"],
    desc: "Página de Facebook e Instagram profesional vinculados. Aprueba cada reel por separado.",
    portal: "https://developers.facebook.com/apps/",
    product: "Facebook Login for Business",
    permissions:
      "pages_show_list, pages_read_engagement, pages_manage_posts, instagram_basic, instagram_content_publish",
  },
  tiktok: {
    name: "TikTok",
    networks: ["TikTok"],
    desc: "Envía el video a tu bandeja de TikTok y termina la publicación en la app.",
    portal: "https://developers.tiktok.com/apps/",
    product: "Login Kit de escritorio y Content Posting API (Upload)",
    permissions: "user.info.basic, video.upload",
  },
  youtube: {
    name: "YouTube",
    networks: ["YouTube"],
    desc: "Sube al canal autorizado con visibilidad pública solicitada.",
  },
};
function accounts() {
  const b = meta.brands.find((item) => item.id === brand);
  const blocks = Object.entries(providers)
    .map(([provider, spec]) => {
      const accounts = data.accounts.filter(
        (a) => spec.networks.includes(a.network) && !a.demo,
      );
      const reuse = meta.brands.filter(
        (other) => other.id !== brand && other[provider],
      );
      const status = accounts.length
        ? "Vinculado"
        : b[provider]
          ? "Por autorizar"
          : "Sin configurar";
      return `<section class="panel stack">
 <div class="row end"><div class="row">${spec.networks.map(badge).join("")}</div><span class="pill ${accounts.length ? "approved" : ""}">${status}</span></div>
 <div><h2>${spec.name}</h2><p>${spec.desc}</p></div>
 ${accounts.map((a) => `<div class="account">${badge(a.network)}<div><h3>${esc(a.label)}</h3><small>${esc(a.remote)}</small></div><button data-do="verify" data-account="${a.id}">Verificar</button></div>`).join("")}
 ${
   provider === "youtube"
     ? googleActions()
     : `
 ${b[provider] ? `<button class="primary" data-do="authorize" data-provider="${provider}">Vincular con ${spec.name}</button>` : ""}
 ${!accounts.length ? `<button class="${b[provider] ? "" : "primary"}" data-do="social" data-provider="${provider}">${b[provider] ? "Cambiar aplicación" : "Configurar " + spec.name}</button>` : ""}`
 }
 ${!b[provider] ? reuse.map((other) => `<button data-do="reuse" data-provider="${provider}" data-source="${other.id}">Usar aplicación de ${esc(other.name)}</button>`).join("") : ""}
 </section>`;
    })
    .join("");
  const tests = data.accounts.filter((a) => a.demo);
  return `<div class="hero"><div><h2>Conecta las cuentas de ${esc(data.name)}</h2>
 <p>Configura cada aplicación y autoriza el acceso en su sitio oficial. Vincular cuentas no publica contenido.</p></div></div>
 <div class="grid">${blocks}</div>
 <details class="panel demos"><summary>Simulación sin envíos · ${tests.length} cuentas de prueba</summary>
 <div class="row">${data.networks.map((n) => `<button data-demo="${n}">${badge(n)} + ${n}</button>`).join("")}</div>
 ${tests.map((a) => `<div class="account">${badge(a.network)}${esc(a.label)}${mode(a)}</div>`).join("")}</details>`;
}
function setupSocial(provider) {
  const spec = providers[provider];
  const preset = provider === "meta" ? meta.meta_public : {};
  dialog.innerHTML = `<form id="social" data-provider="${provider}" autocomplete="off">
 <h2 class="wrap">${spec.name} · ${esc(data.name)}</h2>
 <p>En el <a target="_blank" rel="noopener noreferrer" href="${spec.portal}">portal de desarrolladores</a> configura ${spec.product} para este sistema.</p>
 <label>Retorno local para desarrollo<code>http://${provider === "meta" ? "localhost" : "127.0.0.1"}:8765/oauth/${provider}</code></label>
 <label>Permisos necesarios<code>${spec.permissions}</code></label>
 <small>Si la plataforma exige HTTPS o revisión, completa esos requisitos antes de vincular. Usa los datos de la aplicación, nunca tu contraseña personal.</small>
 <label>${provider === "meta" ? "App ID" : "Client key"}<input required name="key" maxlength="150" value="${esc(preset.key || "")}"></label>
 ${provider === "meta" ? `<label>Configuration ID · Facebook Login for Business<input name="config_id" pattern="[0-9]+" maxlength="100" value="${esc(preset.config_id || "")}"></label>` : ""}
 <label>${provider === "meta" ? "App secret" : "Client secret"}<input required type="password" autocomplete="new-password" name="secret" maxlength="300"></label>
 <div class="group"><button type="button" data-do="close">Cancelar</button><button class="primary">Guardar aplicación</button></div></form>`;
  dialog.showModal();
}
async function chooseAccounts(ticket) {
  history.replaceState(null, "", "/?brand=" + brand + "#accounts");
  const system = brand;
  const options = await call("selection", { ticket });
  if (system !== brand || location.hash !== "#accounts") return;
  dialog.innerHTML = `<form id="selection"><h2 class="wrap">Vincular a ${esc(data.name)}</h2>
 <p>Selecciona el destino de este sistema. Comprueba los nombres e identificadores.</p>
 ${options.map((group, i) => `<label class="pick"><input type="radio" name="index" required value="${i}"><span>${group.map((a) => `<span class="account">${badge(a.network)}<span class="wrap">${esc(a.label)}<br><small>${esc(a.remote)}</small></span></span>`).join("")}</span></label>`).join("")}
 <div class="group"><button type="button" data-do="close">Cancelar</button><button class="primary">Confirmar vínculo</button></div></form>`;
  dialog.dataset.ticket = ticket;
  dialog.showModal();
}
function googleActions() {
  const b = meta.brands.find((item) => item.id === brand);
  return (
    (b.youtube
      ? '<button class="primary" data-do="connect">Vincular canal real</button>'
      : "") +
    (!data.accounts.some((a) => a.network === "YouTube" && !a.demo)
      ? `<button class="${b.youtube ? "" : "primary"}" data-do="google">${b.youtube ? "Cambiar cliente OAuth" : "Configurar YouTube"}</button>`
      : "")
  );
}
function setupGoogle(manual = false) {
  dialog.innerHTML = `<form id="google"><div class="row">${badge("YouTube")}<h2 class="wrap">YouTube · ${esc(data.name)}</h2></div>
 <ol>
 <li>En <a href="https://console.cloud.google.com/" target="_blank" rel="noopener noreferrer">Google Cloud</a>, selecciona o crea un proyecto para este sistema y habilita <b>YouTube Data API v3</b>.</li>
 <li>En Google Auth Platform configura la pantalla de consentimiento. Si tu aplicación está en pruebas, añade tu cuenta de Google a los usuarios de prueba.</li>
 <li>En <b>Clientes</b>, crea un cliente OAuth de tipo <b>Aplicación de escritorio</b>. Guarda su JSON o copia los dos valores del cliente.</li>
 <li>Guarda el cliente aquí. Después pulsa <b>Vincular canal real</b> y autoriza el canal correcto en Google.</li>
 </ol>
 ${
   manual
     ? `<label>ID de cliente de escritorio<input required name="client_id" type="password" autocomplete="off" maxlength="256" pattern=".+[.]apps[.]googleusercontent[.]com" placeholder="Termina en .apps.googleusercontent.com"></label>
 <label>Secreto del cliente<input name="client_secret" type="password" autocomplete="new-password" maxlength="256" required pattern="GOCSPX-.+" placeholder="Empieza por GOCSPX-"></label>`
     : `<label>Cliente de escritorio (.json)<input type="file" name="file" accept="application/json,.json" required></label>`
 }
 <button type="button" data-do="${manual ? "google" : "google-manual"}">${manual ? "Usar archivo JSON" : "Introducir ID y secreto"}</button>
 <small>Se guardará cifrado para este sistema. No lo compartas por chat. Este paso no vincula ni publica nada.</small>
 <div class="group"><button type="button" data-do="close">Cancelar</button><button class="primary">Guardar cliente</button></div></form>`;
  dialog.showModal();
}
function selected() {
  return data.posts.find(
    (p) => p.account === account.id && p.video === video.id,
  );
}
function approvedTargets() {
  return data.posts
    .filter((p) => p.video === video.id && p.status === "approved")
    .map((p) => ({
      post: p.id,
      revision: p.revision,
      account: data.accounts.find((a) => a.id === p.account),
    }));
}
function editor() {
  const p = account && selected();
  const targets = approvedTargets();
  const locked = p && !["draft", "approved"].includes(p.status);
  return `<div class="split"><div class="panel stack"><button data-go="studio">${icon("back")} Mis videos</button>
 <video class="video" controls playsinline src="${src(video)}"></video><div><h3>${esc(video.name)}</h3><small>${info(video)}</small></div>
 ${targets.length > 1 ? `<button class="primary" data-do="batch">Enviar las ${targets.length} versiones aprobadas</button>` : ""}</div>
 ${
   !account
     ? empty(
         "accounts",
         "Elige un destino",
         "Añade una cuenta para preparar el texto.",
         '<button data-go="accounts">Ir a cuentas</button>',
       )
     : `<div class="panel stack"><label>Cuenta de destino<select id="account">${data.accounts.map((a) => `<option value="${a.id}" ${a.id === account.id ? "selected" : ""}>${a.network} · ${esc(a.label)} · ${a.demo ? "Prueba" : esc(a.remote)}</option>`).join("")}</select></label>
 <div class="row">${badge(account.network)}${mode(account)}${p ? pill(p) : ""}</div>
 ${account.network === "TikTok" && !account.demo ? "<small>Solo se envía el video a la bandeja. Añade este texto y confirma la publicación dentro de TikTok.</small>" : ""}
 <form id="draft"><label>Título<input maxlength="100" name="title" required placeholder="El gancho de tu video" value="${esc(p?.title || "")}" ${locked ? "readonly" : ""}></label>
 <label>Descripción<textarea name="description" rows="6" maxlength="5000" required placeholder="Añade contexto, una llamada a la acción y hashtags…" ${locked ? "readonly" : ""}>${esc(p?.description || "")}</textarea></label>
 ${locked ? "" : `<button id="save" class="${p ? "" : "primary"}" ${p ? "disabled" : ""}>${p?.status === "approved" ? "Guardar y retirar aprobación" : "Guardar borrador"}</button>`}</form>
 ${p?.status === "draft" ? '<button class="primary" data-do="approve">Aprobar esta versión</button><small>Al aprobar, autorizas también el envío por MCP a esta cuenta.</small>' : ""}
 ${p?.status === "approved" ? `<div class="group"><button data-do="undo">Retirar aprobación</button><button class="primary" data-do="publish">${account.demo ? "Simular envío" : account.network === "TikTok" ? "Enviar a TikTok" : "Publicar en " + account.network}</button></div>` : ""}
 ${p?.result ? "<p>" + esc(p.result) + "</p>" : ""}</div>`
 }
 </div>`;
}
function posts() {
  return data.posts.length
    ? `<div class="stack">${data.posts
        .map((p) => {
          const a = data.accounts.find((a) => a.id === p.account);
          return `<div class="panel row end"><div class="row">${badge(a.network)}<div class="wrap"><h3>${esc(p.title)}</h3><small>${a.network} · ${esc(a.label)} · v${p.revision}</small></div>${mode(a)}</div><div class="row">${pill(p)}<button data-go="studio/${p.video}/${a.id}">Ver versión →</button></div></div>`;
        })
        .join("")}</div>`
    : empty(
        "history",
        "Aún no hay versiones",
        "Los borradores y los envíos de este sistema aparecerán aquí.",
        '<button data-go="studio">Ir al estudio</button>',
      );
}
function mcp() {
  return `<div class="panel stack"><h2>Acceso para asistentes</h2><p>La clave permite consultar este sistema, subir videos, ver fotogramas y proponer textos. El asistente solo puede enviar versiones que tú apruebes en el estudio.</p>
 <label>Servidor MCP local · Streamable HTTP<code>${location.origin}/mcp/</code></label>
 <p>Usa autenticación Bearer en un cliente compatible. La nueva clave sustituye a la anterior. Guárdala en un gestor de secretos.</p>
 <div class="row"><button data-do="key" class="primary">Generar clave</button><button data-do="revoke">Revocar acceso</button></div>
 <code id="secret" hidden></code>
 <h3>Instrucción sugerida para tu asistente</h3>
 <p>Prepara el contenido para ${esc(data.name)}${data.purpose ? " (" + esc(data.purpose) + ")" : ""}. Revisa varios fotogramas del reel. Propón un título y una descripción para cada cuenta, adaptados a su audiencia. Si necesitas saber qué se dice en el audio, pídeme la transcripción. Guarda los borradores y espera mi aprobación en PublicadorX.</p></div>`;
}
function go(path) {
  if (location.hash === "#" + path) render();
  else location.hash = path;
}
function formDialog(network) {
  dialog.innerHTML = `<form id="create"><h2>${network ? "Cuenta de prueba · " + network : "Nuevo sistema"}</h2>
 <label>Nombre<input name="name" required maxlength="60" autofocus></label>
 ${network ? "" : '<label>Objetivo de contenido (opcional)<input name="purpose" maxlength="160" placeholder="Ej. Ventas de servicios"></label>'}
 <div class="group"><button type="button" data-do="close">Cancelar</button><button class="primary">Añadir</button></div></form>`;
  dialog.dataset.network = network || "";
  dialog.showModal();
}
async function action(btn) {
  const { go: path, demo, do: op } = btn.dataset;
  if (btn.dataset.system)
    return enter(Number(btn.dataset.system), btn.dataset.target);
  if (path) return go(path);
  if (demo) return formDialog(demo);
  switch (op) {
    case "refresh":
      return load();
    case "close":
      return dialog.close();
    case "add":
      return formDialog();
    case "logout":
      await api("/api/logout", {});
      return location.replace("/");
    case "upload":
      return $("#file").click();
    case "verify": {
      btn.textContent = "Verificar";
      const verified = await call("verify/" + btn.dataset.account, {});
      btn.textContent = "Verificada";
      return toast(
        verified.network + " · Identidad confirmada. No se envió contenido.",
      );
    }
    case "reuse": {
      const { provider, source } = btn.dataset;
      if (
        confirm(
          "¿Usar esta aplicación de " +
            providers[provider].name +
            " en " +
            data.name +
            "? Tendrás que autorizar las cuentas por separado.",
        )
      ) {
        await call("reuse/" + provider, { source: Number(source) });
        await load();
        toast("Aplicación configurada. Vincula las cuentas de este sistema.");
      }
      return;
    }
    case "social":
      return setupSocial(btn.dataset.provider);
    case "authorize": {
      const provider = btn.dataset.provider;
      if (
        confirm(
          "¿Autorizar " + providers[provider].name + " para " + data.name + "?",
        )
      )
        location.href = await call("social/" + provider + "/connect", {});
      return;
    }
    case "google-manual":
      return setupGoogle(true);
    case "google":
      return setupGoogle();
    case "connect":
      if (
        confirm(
          "¿Vincular un canal de YouTube a " +
            data.name +
            "? Elige el canal de este sistema en Google.",
        )
      )
        location.href = await call("youtube", {});
      return;
    case "key":
    case "revoke":
      if (
        !confirm(
          "Se invalidará la clave anterior de " + data.name + ". ¿Continuar?",
        )
      )
        return;
      $("#secret").textContent =
        (await call("key", { revoke: op === "revoke" })) || "Acceso revocado.";
      $("#secret").hidden = false;
      return;
    case "batch": {
      const targets = approvedTargets();
      const list = targets.map(
        ({ account: a }) =>
          a.network +
          " · " +
          a.label +
          " · " +
          (a.demo
            ? "Prueba"
            : (a.network === "TikTok" ? "BANDEJA " : "PÚBLICO ") + a.remote),
      );
      if (!confirm("¿Enviar estas versiones aprobadas?\n" + list.join("\n")))
        return;
      const results = await Promise.allSettled(
        targets.map(({ post, revision }) =>
          call("publish", { post, revision }),
        ),
      );
      const failed = results.filter(
        (r) => r.status === "rejected" || r.value.status === "unknown",
      ).length;
      await load();
      toast(
        failed
          ? failed + " envíos por verificar. Revisa Publicaciones."
          : "Proceso completado. Revisa Publicaciones.",
      );
      return;
    }
    case "approve":
    case "undo":
    case "publish": {
      const { id: post, revision } = selected();
      if (
        op !== "undo" &&
        !confirm(
          (op === "approve"
            ? "¿Autorizar el envío, incluso por MCP"
            : "¿Enviar ahora") +
            " a " +
            account.network +
            " · " +
            account.label +
            " (" +
            (account.demo
              ? "simulación"
              : (account.network === "TikTok"
                  ? "BANDEJA DE TIKTOK · "
                  : "PUBLICACIÓN PÚBLICA · ") + account.remote) +
            ")?",
        )
      )
        return;
      if (op === "publish") await call("publish", { post, revision });
      else
        await call("approval", { post, revision, approve: op === "approve" });
      return load();
    }
  }
}
document.addEventListener("click", (e) => {
  const btn = e.target.closest(
    "button[data-do],button[data-go],button[data-demo],button[data-system]",
  );
  if (btn) run(() => action(btn), btn);
});
document.addEventListener("submit", (e) => {
  e.preventDefault();
  const form = e.target,
    values = Object.fromEntries(new FormData(form));
  run(async () => {
    if (form.id === "login") await api("/api/login", values);
    if (form.id === "social") {
      await call("social/" + form.dataset.provider + "/client", values);
      dialog.close();
      toast("Aplicación guardada. Ya puedes iniciar la autorización.");
    }
    if (form.id === "selection") {
      await call("selection", {
        ticket: dialog.dataset.ticket,
        index: Number(values.index),
      });
      dialog.close();
      toast("Vínculo confirmado.");
    }
    if (form.id === "google") {
      const upload = new FormData();
      const file =
        values.file ||
        new File([JSON.stringify({ installed: values })], "desktop.json", {
          type: "application/json",
        });
      upload.set("file", file);
      await call("google-client", upload);
      dialog.close();
      dialog.replaceChildren();
      toast("Cliente guardado. Ahora puedes vincular el canal.");
    }
    if (form.id === "create") {
      const network = dialog.dataset.network;
      if (network) await call("demo", { network, label: values.name });
      else {
        const id = await api("/api/brands", values);
        dialog.close();
        return enter(id, "studio");
      }
      dialog.close();
    }
    if (form.id === "draft")
      await call("draft", {
        ...values,
        video: video.id,
        account: account.id,
        revision: selected()?.revision || 0,
      });
    await load();
  }, e.submitter);
});
document.addEventListener("input", (e) => {
  if (e.target.closest("#draft")) {
    $("#save").disabled = false;
    document
      .querySelectorAll(
        '[data-do="approve"],[data-do="publish"],[data-do="batch"]',
      )
      .forEach((b) => (b.disabled = true));
  }
});
document.addEventListener("change", (e) =>
  run(async () => {
    const el = e.target;
    if (el.id === "brand") {
      return enter(
        Number(el.value),
        tab === "accounts" ? "accounts" : "studio",
      );
    }
    if (el.id === "account") go("studio/" + video.id + "/" + el.value);
    if (el.id === "file" && el.files.length) {
      const f = new FormData();
      f.set("file", el.files[0]);
      if (el.files[0].size > 250 * 1024 ** 2) throw Error("Máximo 250 MiB.");
      toast("Procesando video…");
      const id = await call("videos", f);
      await load();
      go("studio/" + id);
      toast("Video listo para revisar.");
    }
  }),
);
window.onhashchange = () => {
  if (!data) return;
  const target = Number(new URLSearchParams(location.search).get("brand"));
  if (target && target !== brand) return run(() => load(target));
  render();
};
dialog.addEventListener("close", () => {
  if (!dialog.open) {
    dialog.replaceChildren();
    delete dialog.dataset.ticket;
  }
});
run(start);
