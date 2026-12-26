# Cambios

## Sin publicar

**Comprobado con cuentas reales (26 de diciembre de 2026)**
- Vinculación e identidad de Facebook, Instagram, YouTube y TikTok en Xapiensys. No se ha enviado ningún video.
- `PublicadorX.bat` instala y abre el estudio en un Windows 11 real.

**Documentación**
- `TERMINOS.md`: términos de servicio, que TikTok exige para guardar la app.
- Meta: permiso `business_management` para Páginas de un portafolio comercial.
- TikTok: uso del Sandbox y cómo cambiar de aplicación.

## 1.1.0 — 25 de diciembre de 2026

**Nuevo**
- Al subir uno o varios videos se preparan solos: análisis, copia válida para todas las redes si hace falta (vertical 1080 × 1920, MP4 H.264 + AAC, −14 LUFS) y un texto distinto por cuenta. Se puede desactivar en cada sistema.
- `PublicadorX.bat`: en Windows, un doble clic instala lo que falte, lo deja encendido y lo abre.
- `deploy/oracle.sh`: crea el servidor gratuito de Oracle desde Cloud Shell.
- `deploy/servidor.sh`: instala o actualiza un servidor con HTTPS sin configurarlo a mano.
- «Revisar y publicar»: todos los videos con sus textos editables, y un solo botón para publicarlos o programarlos con ritmo (uno cada día, cada 12 horas…).

**Corregido**
- La confirmación con varios videos solo nombraba el primero. Ahora agrupa cada destino bajo su archivo.
- La opción interna `make_compatible` no hacía nada.

## 1.0.0 — 25 de diciembre de 2026

Primera versión completa sobre el prototipo original.

**Nuevo**
- Aprobación ligada a archivo, cuenta, textos, hashtags y opciones, comprobada también en la base de datos.
- Cola persistente con programación, conciliación tras reinicios y protección contra envíos dobles.
- Conectores para Facebook, Instagram, YouTube, TikTok (bandeja y directa), X, LinkedIn y Threads.
- Cliente OAuth de Google separado para agentes.
- Análisis: escenas, volumen, silencios, OCR, transcripción y comprensión. Redacción por red con avisos de datos sin respaldo.
- Proveedores de IA intercambiables con registro de uso y coste estimado.
- 23 herramientas MCP con permisos, varias credenciales por sistema, registro y OAuth 2.1 para asistentes remotos.
- Interfaz nueva: estudio, biblioteca, calendario, publicaciones, analíticas, sistemas, IA, integraciones y configuración.
- Preparación de video: vertical, cuadrado, compresión, volumen y subtítulos incrustados o SRT.
- Copias diarias, restauración, Docker con HTTPS, scripts para Windows y Linux.

**Cambiado**
- Graph API de Meta de v24.0 a v27.0.
- Límite por archivo de 250 MiB a 1 GiB. Se admiten MOV, WebM, MKV y AVI, con conversión.
- Las sesiones sobreviven a un reinicio.

**Al actualizar desde el prototipo** las versiones aprobadas vuelven a pendientes.
