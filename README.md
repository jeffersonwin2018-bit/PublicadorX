# PublicadorX

Estudio privado para preparar, aprobar y publicar videos cortos en varias redes. Cada **sistema** (Xapiensys, Jinfax o los que crees) tiene su propia biblioteca, textos, cuentas, IA, métricas y credenciales. La IA y los asistentes proponen; solo el propietario aprueba.

Flujo: elegir sistema → subir uno o varios videos → se adaptan y se escriben los textos de cada red → revisar el conjunto → publicar o programar → ver el resultado de cada red. Los textos automáticos necesitan una IA conectada.

## Arrancar

Necesitas Python 3.12 o posterior y FFmpeg.

Linux o macOS:

```bash
./iniciar.sh
```

Windows (PowerShell):

```powershell
powershell -ExecutionPolicy Bypass -File .\iniciar.ps1
```

Docker:

```bash
docker compose up -d --build
```

Abre <http://127.0.0.1:8765> y crea la contraseña. Para añadir OCR y transcripción local, usa `./iniciar.sh --ia`, `.\iniciar.ps1 -IA` o `PX_IA=1` en Docker.

**¿Vienes de la primera versión?** Sustituye el código y conserva la carpeta `.data` completa, incluida `master.key`. Al arrancar se guarda una copia de la base y se migra. Se conservan contraseña, clientes OAuth, cuentas, videos y claves MCP. Las versiones que estaban aprobadas vuelven a «Pendiente de aprobación», porque aquella aprobación no fijaba el archivo ni las opciones.

## Conectar las redes

En **Cuentas sociales** cada red muestra los pasos y la dirección de retorno exacta. Los secretos se escriben ahí y se guardan cifrados. Detalle, permisos y límites de cada red: [INTEGRATIONS.md](INTEGRATIONS.md).

La **cuenta de demostración** permite recorrer todo el flujo sin enviar nada.

## IA

En **Inteligencia artificial** puedes conectar Claude, OpenAI, Gemini, Ollama u otro servicio compatible, por sistema. Sin proveedor siguen funcionando la detección de escenas y audio, el OCR y la transcripción local. En ese caso los textos los puede escribir tu asistente por MCP, sin pagar una API aparte.

## Claude Code

1. En **Integraciones y MCP** crea una credencial y elige permisos.
2. Copia el comando que aparece y ejecútalo en tu equipo.
3. En Claude Code, comprueba con `/mcp` y pide: «Mira el último video y propón textos para cada red».

Para subir un archivo sin que pase por el modelo, con la clave en la variable `PX_MCP_KEY`:

```bash
.venv/bin/python subir.py /ruta/al/reel.mp4
```

ChatGPT necesita un servidor propio con HTTPS: [DEPLOYMENT.md](DEPLOYMENT.md#conectar-chatgpt).

## Mantenimiento

```bash
.venv/bin/python -m publicadorx estado
```

```bash
.venv/bin/python -m publicadorx respaldar
```

Con el servidor detenido:

```bash
.venv/bin/python -m publicadorx restaurar .data/backups/ARCHIVO.sqlite
```

```bash
.venv/bin/python -m publicadorx clave
```

## Pruebas

```bash
tests/run.sh
```

En Windows: `.\.venv\Scripts\python.exe -m unittest`. Usan carpetas temporales y respuestas simuladas. Nunca envían nada a una red.

## Más documentación

[ARCHITECTURE.md](ARCHITECTURE.md) · [INTEGRATIONS.md](INTEGRATIONS.md) · [DEPLOYMENT.md](DEPLOYMENT.md) · [ROADMAP.md](ROADMAP.md) · [TODO.md](TODO.md) · [CHANGELOG.md](CHANGELOG.md)
