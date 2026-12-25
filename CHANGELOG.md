# Cambios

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
