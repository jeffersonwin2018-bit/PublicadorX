# Pendiente

## Lo que solo puede hacer el propietario

- [x] Meta: pegar el App Secret y autorizar Página e Instagram de Xapiensys
- [ ] Jinfax: sin cuentas por decisión del propietario, que publica a mano. Para conectarlo hacen falta una Página con Instagram profesional, y un canal de YouTube y un TikTok distintos de los de Xapiensys
- [x] Google: autorizar el canal de Xapiensys y confirmar su ID
- [ ] Google: volver a autorizar cada 7 días mientras la app siga «En pruebas»; auditoría para publicar en público
- [ ] Google: crear el cliente OAuth para agentes de IA
- [x] TikTok: crear la app con Login Kit y Content Posting API (Sandbox, solo bandeja)
- [ ] TikTok: revisión y auditoría de la app para publicar en público
- [ ] Conectar un proveedor de IA o un asistente por MCP
- [ ] Completar la identidad de cada sistema (público, productos, palabras vetadas)
- [ ] Autorizar el primer envío real

## Sin verificar

- [ ] Envío, consulta de estado y métricas contra las API reales (la vinculación y la identidad ya están comprobadas en Facebook, Instagram, YouTube y TikTok)
- [x] `PublicadorX.bat` e `iniciar.ps1` en un Windows 11 real
- [ ] Arranque automático tras reiniciar Windows (la tarea programada existe y funciona, pero no se ha reiniciado el equipo); servicio de systemd en un Linux de escritorio
- [ ] `deploy/oracle.sh` en una cuenta real (se probó con la herramienta oficial de Oracle contra una API simulada)
- [ ] Servidor ARM de Oracle (todas las dependencias existen para ARM; la imagen no se ha construido ahí)
- [ ] `deploy/servidor.sh` en un VPS real (se probó con Docker ya instalado y HTTPS local) y certificado público de Caddy
- [ ] Conexión desde ChatGPT real (el flujo OAuth se probó con un cliente propio; Claude Code ya conecta)
- [ ] Transcripción en español con videos reales (se comprobó con voz sintética en inglés)

## Mejoras

- [ ] Avisos por correo o Telegram
- [ ] Imagen propia como portada
- [ ] Imágenes como publicación (hoy se guardan en la biblioteca, no se envían)
