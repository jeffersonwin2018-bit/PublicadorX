# Arquitectura

Un proceso de Python (FastAPI) sirve la web, la API, el servidor MCP y la cola. Los datos viven en SQLite y en una carpeta de archivos. No hay Redis, Postgres ni compilación de la interfaz: con un propietario y un servidor no aportan nada y sí más piezas que mantener.

## Mapa

| Archivo | Qué hace |
| --- | --- |
| `publicadorx/web.py` | Rutas, sesión, CSRF, cabeceras, retorno OAuth |
| `db.py` | Esquema, migraciones (`PRAGMA user_version`), disparadores, cifrado |
| `posts.py` | Borradores, aprobación, programación, envío, resolución de dudas |
| `jobs.py` | Cola persistente, reintentos, consulta de estado, métricas |
| `systems.py` | Sistemas, clientes OAuth, cuentas |
| `connectors/` | Un archivo por red sobre la interfaz de `base.py` |
| `platforms.py` | Límites de texto y formato por red |
| `media.py` | Validación, miniaturas, conversión, SRT |
| `ai.py` | Proveedores de IA intercambiables, uso y coste |
| `analysis.py`, `copywriter.py`, `insights.py` | Análisis, redacción, métricas y comparaciones |
| `mcp_server.py`, `keys.py`, `authserver.py` | Herramientas, credenciales y OAuth 2.1 para asistentes remotos |
| `security.py`, `backup.py`, `config.py` | Contraseña, sesiones, auditoría, copias, entorno |
| `web/js/` | Interfaz en módulos nativos, un archivo por sección en `views/` |

## La aprobación

`approvals` guarda una fotografía de lo aprobado: sistema, cuenta, red, ID remoto, SHA-256 del archivo, título, descripción, hashtags, opciones y revisión. Se comprueba en tres sitios:

1. **Servidor.** Solo una sesión del propietario llega a `posts.approval`. No existe herramienta MCP para aprobar.
2. **Base de datos.** Los disparadores impiden que una publicación pase a aprobada, programada, en cola o enviando si no hay una aprobación vigente que coincida en todos esos campos. También impiden cambiar el destino, editar sin perder la aprobación, reenviar algo publicado o modificar una aprobación antigua.
3. **Momento de enviar.** La cola vuelve a comprobar el archivo y la identidad de la cuenta.

Si el propietario fijó una fecha, un asistente no puede adelantarla, cambiarla ni cancelarla.

## Preparación al subir

El trabajo `prepare` analiza el archivo, crea si hace falta una copia que cumple los requisitos de todas las redes (`media.network_changes`) y escribe un borrador por cuenta sobre esa copia. Es una sola copia, no una por red: los reels comparten formato y lo que cambia es el texto. Nunca aprueba ni envía. Los videos subidos por MCP no se adaptan solos: el asistente usa `preparar_video`.

## Envíos

```
borrador → pendiente → aprobada → (programada) → en cola → enviando → procesando → publicada
                                                      ↘ fallida · por verificar · bandeja (TikTok)
```

- Cada destino es una fila y un trabajo distintos. Un fallo no detiene a los demás.
- Solo se reintenta si consta que la red **no** publicó. Ante la duda, el estado es «Por verificar», se sigue consultando y nunca se reenvía solo.
- El intento anota su fase antes de la petición definitiva. Tras un reinicio se concilia con la red en lugar de repetir.
- Una programación que se retrasa más de lo tolerado (180 minutos por defecto) no sale tarde: avisa.
- Un arrendamiento en la base impide que dos procesos atiendan la misma cola.

## Seguridad

- Contraseña con scrypt y límite de intentos. Sesión en cookie `HttpOnly` y `SameSite`, con solo su resumen en la base.
- Toda escritura exige cabecera propia y mismo origen. CSP sin scripts ni estilos en línea.
- Tokens, secretos y claves de IA cifrados con Fernet (`master.key`). Si falta la clave, el arranque se detiene en vez de crear otra.
- Claves MCP guardadas como resumen, con permisos, auditoría y revocación inmediata.
- FFmpeg solo abre archivos locales de formatos conocidos.
- Las métricas nunca se rellenan: lo que una red no entrega es `NULL` y se muestra como «—».

Límite conocido: quien controle el equipo, la carpeta de datos o el navegador del propietario controla el estudio. Si un agente con acceso a la terminal corre en la misma máquina, ejecútalo con otro usuario del sistema.

## Decisiones

| Decisión | Motivo |
| --- | --- |
| SQLite en modo WAL | Un solo servidor y un solo propietario. Pasar a Postgres solo compensa con varios procesos |
| Módulos JS sin compilar | Se instala sin Node y no arrastra dependencias |
| Transcripción y OCR opcionales | Pesan unos 600 MB; no todos los necesitan |
| Análisis en caché por archivo y sistema | No se paga dos veces y no se mezcla información entre marcas |
| Cliente OAuth de Google aparte para agentes | Google lo exige y no permite cambiarlo después |
