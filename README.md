# PublicadorX

Estudio privado con una sola contraseña de propietario. Cada sistema tiene su propio objetivo de contenido, configuración de plataformas, cuentas, videos, versiones y clave MCP revocable. Comparten la instalación y la base de datos. Es un prototipo local de desarrollo.

## Arranque

Usa Python 3.12, FFmpeg y FFprobe con H.264. Desde la raíz del proyecto ejecuta

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -m unittest -v
.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8765 --no-access-log
```

Abre el navegador de la misma máquina en el host `127.0.0.1`, puerto `8765`. En el primer acceso el propietario crea la contraseña. El servidor guarda la sesión en memoria durante 12 horas. Usa un solo proceso. Mantén el servidor en loopback y la máquina bajo tu control. Quien acceda primero puede crear el propietario. No lo expongas a Internet.

## Flujo

1. En **Mis sistemas** elige **Jinfax** para contenido personal o **Xapiensys** para ventas. Pulsa **Nuevo sistema** para añadir otros. El objetivo de cada sistema se comparte con su asistente en la herramienta consultar_marca.
2. En **Cuentas**, configura las aplicaciones o abre **Simulación sin envíos**. Xapiensys aparece primero. Ambos sistemas empiezan con Facebook e Instagram a través de Meta Business, TikTok y YouTube. Los nuevos sistemas también admiten simulaciones de X y LinkedIn.
3. En **Estudio**, sube un MP4 H.264 de hasta 250 MiB. Reproduce el video y elige una cuenta. Prepara su título y descripción o pide a un asistente MCP que lo haga. Pulsa actualizar para ver los cambios externos después de guardar tus ediciones.
4. Revisa cada versión y pulsa **Aprobar esta versión**. Esto permite a un cliente MCP enviar esa versión inmediatamente. Puedes retirar el permiso antes de que comience el envío. Editar el texto invalida la aprobación.
5. Publica por cuenta o usa el botón de envío conjunto si hay varias versiones aprobadas del mismo video. Cada destino tiene un resultado independiente en **Publicaciones**. Si ves «Por verificar» o un envío se interrumpió, revisa el proveedor antes de volver a subir el archivo. El sistema evita reintentos automáticos y dobles envíos del mismo registro.

## Asistentes

Genera una clave en **Conexión MCP** para el sistema elegido. Se muestra una vez. Generar otra revoca la anterior. El servidor usa MCP Streamable HTTP en `http://127.0.0.1:8765/mcp/` con cabecera `Authorization: Bearer` seguida de la clave. No compartas la contraseña del estudio. Da a cada cliente únicamente la clave de su sistema.

Por ejemplo, con Claude Code local y la clave ya cargada en la variable privada `PX_MCP_KEY`, esta configuración de usuario admite expansión de variables en la cabecera. No guardes el valor de la clave en el repositorio.

```json
{
  "mcpServers": {
    "publicadorx": {
      "type": "http",
      "url": "http://127.0.0.1:8765/mcp/",
      "headers": {"Authorization": "Bearer ${PX_MCP_KEY}"}
    }
  }
}
```

El cliente de archivos permite subir un video desde la misma máquina sin enviar al modelo el archivo en base64.

```bash
.venv/bin/python subir.py /ruta/al/reel.mp4
```

El cliente devuelve el identificador del video. Las herramientas MCP disponibles son

| Herramienta | Función |
| --- | --- |
| consultar_marca | Listar cuentas, videos, borradores y estados |
| subir_bloque | Subir un archivo por partes de hasta 2 MiB |
| ver_fotograma | Leer una imagen del segundo indicado |
| proponer_texto | Crear o editar una versión por cuenta |
| publicar_aprobado | Enviar la versión aprobada por su ID y revisión |

El asistente conectado interpreta los fotogramas y redacta las propuestas. No hay transcripción, análisis automático del audio ni modelo de IA integrado. Para conectar ChatGPT desde Internet hará falta una implementación remota con HTTPS, autenticación compatible y aislamiento de los datos. No se ha probado en ChatGPT ni Claude Code. Las restricciones de MCP protegen la API. Un agente con permisos directos sobre el proceso, el navegador del propietario o la base de datos podría eludirlas. Para aislarlo, ejecuta el cliente con otro usuario y sin esos permisos.

## Conectar las cuentas de Xapiensys y Jinfax

Abre **Mis sistemas → Xapiensys → Cuentas**. Usa el navegador de la máquina del servidor con el host y el puerto indicados en Arranque. Introduce los datos de la aplicación solo en el formulario privado. El inicio de sesión y la autorización se hacen en cada proveedor. Los conectores se han probado con respuestas simuladas. Las direcciones de retorno locales son para desarrollo. Si un proveedor requiere HTTPS, un dominio verificado, revisión o acceso avanzado, será necesario resolver ese requisito antes de usar la integración. No expongas este servidor local a Internet.

Cuando termines con Xapiensys, abre **Jinfax → Cuentas**. Para cada proveedor puedes configurar otro cliente o pulsar **Usar aplicación de Xapiensys**. Este botón copia únicamente la configuración del cliente OAuth. Los permisos se solicitan por separado para cada marca. Revisa los destinos y pulsa **Confirmar vínculo**. Una cuenta con el mismo identificador remoto en la misma red no puede quedar en ambos sistemas. En TikTok el identificador depende de la aplicación.

Usa **Verificar** para comprobar que el proveedor sigue devolviendo la identidad esperada sin publicar contenido. La verificación de identidad no garantiza permisos de publicación ni sustituye la aprobación de cada versión.

### Meta Business

1. En [Meta for Developers](https://developers.facebook.com/apps/) configura una aplicación con Facebook Login for Business. Crea una configuración general con token de usuario. Meta permite automáticamente `http://localhost:8765/oauth/meta` en desarrollo. El estudio redirige la respuesta al mismo puerto en 127.0.0.1 para validar la sesión, el sistema y el estado de la solicitud. Solicita `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_basic` e `instagram_content_publish`.
2. Pulsa **Configurar Meta Business**, guarda App ID, Configuration ID y App secret y pulsa **Vincular con Meta Business**. Autoriza la Página y su Instagram profesional vinculado. El selector muestra las parejas disponibles entre las primeras 100 páginas devueltas. Confirma los identificadores antes de guardar.
3. Prepara y aprueba una versión por red. En cada reel se combinan el título y la descripción, separados por una línea en blanco. Los dos destinos son independientes. La aceptación de una carga no garantiza que el proveedor publique el video.

Para precargar los dos identificadores públicos en el formulario puedes guardar `{"key":"123","config_id":"456"}` en `.data/meta-public.json` con los valores de tu aplicación. Guarda el secreto solo en el formulario privado.

### TikTok

1. En [TikTok for Developers](https://developers.tiktok.com/apps/) configura Login Kit de escritorio y Content Posting API con Upload. Solicita `user.info.basic` y `video.upload`. El retorno local es `http://127.0.0.1:8765/oauth/tiktok`.
2. Pulsa **Configurar TikTok**, guarda Client key y Client secret y autoriza la cuenta. Confirma el perfil del sistema seleccionado.
3. El envío aprobado sube solo el video al flujo de bandeja. Abre la notificación de TikTok, pega el texto aprobado, revisa las opciones de privacidad y divulgación comercial y termina la publicación en la app. El estado `inbox` indica una carga aceptada. Direct Post no está implementado.

### YouTube

Sigue estos pasos para cada sistema que vaya a usar YouTube.

1. En **Mis sistemas** abre **Cuentas** del sistema adecuado y pulsa **Configurar YouTube**.
2. En [Google Cloud](https://console.cloud.google.com/) crea o selecciona un proyecto y habilita **YouTube Data API v3**. En **Google Auth Platform** configura el consentimiento y, si está en modo de pruebas, añade tu cuenta entre los usuarios de prueba.
3. En **Clientes** crea un cliente OAuth de tipo **Aplicación de escritorio** y descarga su JSON. Guárdalo fuera del repositorio. Selecciónalo en el formulario privado de PublicadorX. Si la descarga falla, pulsa **Introducir ID y secreto** y copia ambos valores desde Google en los campos privados. Nunca los envíes por chat. El estudio guarda el identificador y secreto cifrados para ese sistema.
4. Pulsa **Vincular canal real**, comprueba el nombre del sistema y selecciona el canal en Google. Autoriza los permisos de lectura y carga en el navegador de la misma máquina que ejecuta el servidor. Usa el host y puerto indicados arriba. La devolución OAuth usa la ruta `/oauth/callback`. Verifica el identificador del canal en **Cuentas** antes de aprobar publicaciones.
5. Para retirar los permisos del proveedor, gestiona las conexiones de terceros de tu cuenta de Google. Revocar una clave MCP en PublicadorX solo retira el acceso del asistente.

La publicación solicita visibilidad **pública**. Google puede limitar los videos de proyectos sin auditar a privados. El resultado muestra la privacidad devuelta por la API. La aceptación del archivo no garantiza que el procesamiento posterior termine. Esta integración solo se ha probado con respuestas simuladas.

## Datos y pruebas

La carpeta privada `.data/` contiene SQLite, videos, cargas parciales y la clave local de cifrado de las credenciales y tokens de las plataformas. Puedes cambiarla con `PX_DATA`. Mantén esa carpeta fuera de Git y de cualquier copia del entorno compartida. No hay limpieza automática de archivos incompletos. Las pruebas usan una carpeta temporal, un puerto local libre, un video generado con FFmpeg y el cliente del SDK oficial de MCP. No envían videos a redes sociales.
