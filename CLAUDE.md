# PublicadorX · Continuación para Claude Code

**Empieza por aquí.** Este ZIP contiene el árbol de trabajo del proyecto jeffersonwin2018-bit/PublicadorX. Incluye archivos que todavía no estaban en Git. Conserva el código del ZIP si el repositorio remoto está vacío o desactualizado. El README.md documenta el arranque, las API de las redes y el cliente MCP.

## Objetivo y reglas del propietario

Construir un estudio privado de publicación de reels en español. Prioridad 1, Xapiensys (ventas). Prioridad 2, Jinfax (personal). Cada sistema administra su propio contenido, cuentas y clave MCP. Ambos usan Facebook, Instagram profesional, TikTok y YouTube. Se pueden crear más sistemas. X y LinkedIn quedan para después.

El propietario revisa el video, el título y la descripción por destino. Solo él aprueba desde la web. ChatGPT y Claude Code pueden proponer contenido y enviar solo la revisión aprobada para la cuenta exacta. Toda edición retira la aprobación. Conserva el control en el servidor, el aislamiento entre sistemas y la protección contra doble envío. No hay autorización para publicar un video de prueba.

## Estado comprobado al exportar

| Parte | Avance | Pendiente |
| --- | --- | --- |
| Estudio | Dos sistemas, contraseña de propietario en la instalación original, carga MP4 H.264, previsualización, versiones, aprobación por cuenta e historial | Probar las conexiones reales. La base original tiene cero cuentas vinculadas, cero videos y cero publicaciones |
| Google | Proyecto publicadorx, YouTube Data API v3 habilitada, consentimiento externo en pruebas, dos usuarios de prueba, cliente de escritorio PublicadorX Estudio guardado cifrado para ambos sistemas en la máquina original | Terminar OAuth y confirmar cada canal por nombre e ID antes de vincular. El propietario indicó que la cuenta de Google cuyo usuario empieza por infajefferson administra el canal principal. No usar para YouTube la cuenta anterior que el propietario reportó suspendida. Respetar las restricciones de la plataforma |
| Meta | App PublicadorX en desarrollo y configuración PublicadorX Reels creada en Facebook Login for Business con token de usuario. Los dos identificadores públicos se incluyen en meta-public.json | El propietario debe introducir App secret en el formulario privado. Autorizar por separado la Página y el Instagram profesional asociado. Xapiensys tiene el par según el propietario. Verificar que Jinfax cumple los requisitos |
| TikTok | Implementados OAuth con PKCE y envío a bandeja | Falta entrar en TikTok for Developers y configurar Login Kit de escritorio y Content Posting API. El usuario termina la publicación y el texto en TikTok. Direct Post sigue pendiente |
| MCP | Servidor local con clave por sistema. Carga en bloques, lectura de fotogramas, borradores y envío aprobado | Falta probar con clientes reales. El asistente redacta textos. No hay análisis automático de audio ni generación integrada en el servidor |

## Qué hacer primero

1. Ejecutar las pruebas desde la carpeta extraída. Se necesita Python 3.12 y FFmpeg con ffprobe y libx264 en PATH. No hacen falta Node ni un compilador para servir web/. Node sirve para comprobar la sintaxis de JavaScript.
2. En la instalación original conservar .data/ y su master.key. La máquina original tenía el cliente de Google cargado en ambos sistemas y la autorización de Xapiensys iniciada. Si expiró, reiniciar desde **Cuentas → Vincular canal real**. No reutilizar URLs, códigos ni estados OAuth previos. Confirmar si ambos canales están bajo el mismo administrador. Usar únicamente cuentas elegibles y autorizadas. Comprobar el ID devuelto por cada proveedor y pulsar **Verificar** sin subir contenido.
3. En una instalación nueva se inicializan Jinfax y Xapiensys al arrancar. Crear la contraseña en el navegador local. Importar de forma privada el JSON de escritorio de Google o usar **Introducir ID y secreto**. Esta segunda vía se usó porque Chromium no guardó la descarga. Para Jinfax se puede elegir **Usar aplicación de Xapiensys** y autorizar otro canal. No se copian tokens.
4. Completar Meta y TikTok siguiendo el README. Para Meta usar el retorno http://localhost:8765/oauth/meta permitido por Meta en desarrollo. El estudio redirige a 127.0.0.1 para validar la sesión. Usar el host 127.0.0.1 para abrir el estudio y para los retornos de Google y TikTok.
5. Antes de activar YouTube desde agentes, separar el cliente OAuth de agente del cliente estándar según indicó Google en su consola. Actualmente el código usa el mismo cliente de la marca para la web y MCP. Añadir control de origen, credenciales y autorización de agente por canal, comprobar que el ID coincide y probar que se bloquea el envío si falta el permiso correspondiente. No se configuró el cliente de agente.
6. Validar el flujo de cada marca con simulaciones. Las respuestas externas en las pruebas son simuladas. Nunca usar cuentas reales para las pruebas de envío. Un estado «Por verificar» requiere revisar el destino antes de intentar otro envío.

## Arranque rápido en Linux o macOS

Desde la raíz de una copia nueva, con FFmpeg instalado y sin definir PX_DATA para usar la carpeta local predeterminada.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python -m unittest -v
mkdir -p -m 700 .data
cp -n meta-public.json .data/meta-public.json
.venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8765 --no-access-log
```

En Windows con PowerShell y FFmpeg en PATH, desde una copia nueva

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m unittest -v
New-Item -ItemType Directory -Path .data -Force | Out-Null
if (!(Test-Path .data\meta-public.json)) { Copy-Item meta-public.json .data\meta-public.json }
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8765 --no-access-log
```

Abrir http://127.0.0.1:8765 en la misma máquina. Las pruebas se han ejecutado en Linux. El estudio usa un único proceso y sesiones en memoria. Mantenerlo en loopback. Para ChatGPT remoto queda pendiente diseñar HTTPS y autenticación compatible. No exponer este servidor directamente.

## Mapa del código

- app.py gestiona el propietario, las rutas FastAPI, OAuth y las selecciones efímeras de cuentas.
- core.py contiene SQLite, cifrado, sistemas, videos, revisión, aprobación y envío.
- social.py y youtube.py implementan los proveedores. Revisar permisos y límites antes de producción.
- bridge.py implementa las cinco herramientas MCP. subir.py es el cliente de carga.
- web/ contiene toda la interfaz. test_studio.py y test_social.py cubren las pruebas locales.

## Límites de la copia

Por seguridad se excluyen la base SQLite, clave maestra, sesiones, tokens, secretos de clientes, archivos privados, entorno virtual, cachés y metadatos de Git. El ZIP permite continuar programando sin acceso a cuentas. Las aplicaciones de Google y Meta ya creadas se administran en las consolas originales y no se transfieren con el ZIP. Nunca pedir secretos por chat o subirlos al repositorio.
