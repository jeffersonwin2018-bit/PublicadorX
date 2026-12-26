# Integraciones

**Estado a 26 de diciembre de 2026.** Los siete conectores están escritos y probados con respuestas simuladas. **Facebook, Instagram, YouTube y TikTok ya vinculan cuentas reales y confirman su identidad.** Ningún envío se ha probado contra una cuenta real. Las reglas de cada red se consultaron en diciembre de 2026 y cambian a menudo.

| Red | Vincular | Publicar | Métricas | Qué falta fuera del código |
| --- | --- | --- | --- | --- |
| Facebook (Página) | Sí | Reels | Sí | Nada en Xapiensys |
| Instagram profesional | Sí | Reels | Sí | Nada en Xapiensys; debe estar asociado a la Página |
| YouTube | Sí | Shorts y videos | Sí | Auditoría para publicar en público |
| TikTok | Sí | Bandeja y directa | Con `video.list` | Revisión y auditoría para publicar en público |
| X, LinkedIn | Sí | Sí | X sí; LinkedIn no | Crear la app. X cobra por uso |
| Threads | Sí | Sí | Con permiso | Servidor con HTTPS: Threads descarga el video de tu dominio |

Direcciones de retorno en tu equipo (con dominio, cambia el origen por el tuyo):

| Red | Retorno |
| --- | --- |
| Meta | `http://localhost:8765/oauth/meta` |
| YouTube | `http://127.0.0.1:8765/oauth/callback` |
| TikTok, LinkedIn, X | `http://127.0.0.1:8765/oauth/tiktok`, `/oauth/linkedin`, `/oauth/x` |

Una cuenta solo aparece como verificada cuando la API devuelve su identidad y el propietario la confirma. La misma cuenta no puede estar en dos sistemas.

## Meta

1. En [Meta for Developers](https://developers.facebook.com/apps/) abre la app **PublicadorX** y copia la clave secreta en *Configuración → Básica*.
2. En **Cuentas sociales → Meta → Configurar aplicación** pégala. El ID de la app y el de la configuración ya vienen rellenos desde `meta-public.json`.
3. Pulsa **Vincular cuenta**, autoriza y elige la Página con su Instagram.

- Versión de la Graph API: v27.0. La v24.0 que usaba el proyecto [caducó en octubre de 2026](https://developers.facebook.com/docs/graph-api/changelog).
- Si las Páginas pertenecen a un portafolio comercial, la configuración de Facebook Login for Business necesita el permiso `business_management`. Sin él, la autorización responde «no incluye ninguna cuenta publicable».
- Solo se conectan Páginas, no perfiles personales de Facebook.
- En modo desarrollo solo funcionan las cuentas con un rol en la app. Para el alcance de Instagram hace falta el permiso `instagram_manage_insights`.
- [Reels de Facebook por API](https://developers.facebook.com/documentation/video-api/guides/reels-publishing): de 3 a 90 segundos y 30 publicaciones cada 24 horas.

## YouTube

1. En [Google Cloud](https://console.cloud.google.com/auth/clients), proyecto `publicadorx`, usa el cliente de escritorio **PublicadorX Estudio**.
2. Importa su JSON o escribe ID y secreto, y pulsa **Vincular cuenta**. Comprueba el nombre y el ID del canal antes de confirmar.
3. **Para que un asistente pueda enviar a YouTube**, crea otro cliente y marca *Use this client for an AI-powered agent*. [Esa casilla no se puede cambiar después](https://support.google.com/cloud/answer/15549257?hl=en). Configúralo en *Envíos de asistentes de IA* y autoriza el mismo canal: si el ID no coincide, se rechaza.

- Mientras la app de Google esté «En pruebas», el permiso caduca a los 7 días y hay que volver a autorizar.
- [Los videos subidos por proyectos sin auditar quedan en privado](https://developers.google.com/youtube/v3/docs/videos/insert). El resultado muestra la visibilidad que devolvió la API, no la que se pidió.
- No uses la cuenta de Google que se reportó suspendida.

## TikTok

1. En [TikTok for Developers](https://developers.tiktok.com/apps/) crea una app con Login Kit (escritorio) y Content Posting API.
2. Permisos mínimos: `user.info.basic` y `video.upload`. Para publicar directamente, `video.publish`. Para métricas, `video.list`.
3. Registra el retorno y guarda Client key y Client secret en el estudio.

- **Sandbox**: permite usar la bandeja sin enviar la app a revisión. Exige URL de términos ([TERMINOS.md](TERMINOS.md)) y de privacidad. Añade cada cuenta en *Target Users*; si falta, TikTok responde `non_sandbox_target`.
- La página de TikTok no ofrece renovar la clave de un Sandbox. Para cambiarla, crea otro copiando el actual, desvincula la cuenta en el estudio, guarda las claves nuevas y vuelve a vincular. El estudio no permite cambiar de aplicación con una cuenta vinculada.
- **Bandeja** (predeterminada): el video llega a tu app de TikTok; tú pegas el texto y publicas. El estudio lo muestra como «En bandeja», nunca como publicado.
- **Directa**: el estudio consulta las opciones de tu cuenta y te obliga a elegir visibilidad. [Sin auditoría de TikTok](https://developers.tiktok.com/docs/en/content-sharing-guidelines), solo admite visibilidad privada.

## X, LinkedIn y Threads

Están en **Más redes**. X funciona con pago por uso; revisa el precio en tu consola antes de activarlo. LinkedIn publica en el perfil personal y no ofrece métricas con esos permisos.

## IA

| Proveedor | Redacción | Transcripción |
| --- | --- | --- |
| Claude | Sí | No |
| OpenAI y compatibles | Sí | Sí |
| Gemini, Ollama | Sí | No |
| Whisper local | — | Sí, gratis; descarga el modelo de Hugging Face la primera vez |
| Tu asistente por MCP | Sí | Sí |

La IA recibe la identidad de la marca, la transcripción, el texto en pantalla y hasta 10 fotogramas. Las cifras, precios y promesas que no aparecen en ese material se marcan con un aviso. Claude Opus 5.6 exige que tu organización permita conservar los datos 30 días.

## Herramientas MCP

| Permiso | Herramientas |
| --- | --- |
| leer | `consultar_marca`, `estado_conexiones`, `consultar_biblioteca`, `ver_fotograma`, `consultar_analisis`, `consultar_trabajo`, `consultar_propuestas`, `listar_publicaciones`, `consultar_estado`, `consultar_calendario` |
| subir | `subir_bloque`, `preparar_video` |
| analizar | `analizar_video`, `guardar_analisis`, `guardar_transcripcion` |
| proponer | `generar_propuestas`, `guardar_propuestas`, `proponer_texto` |
| publicar | `publicar_aprobado` |
| programar | `programar_aprobado`, `cancelar_programacion` |
| metricas | `consultar_metricas`, `consultar_recomendaciones` |

Las cinco herramientas originales conservan su nombre.
