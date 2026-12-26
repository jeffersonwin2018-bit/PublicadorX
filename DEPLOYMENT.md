# Instalación y servidor

## En tu equipo

`./iniciar.sh` o `.\iniciar.ps1`. Solo escucha en 127.0.0.1.

Para que arranque solo:

- Linux: `./iniciar.sh --servicio` (servicio de usuario de systemd)
- Windows: doble clic en `PublicadorX.bat`. Instala Python y FFmpeg si faltan, arranca al iniciar sesión y abre el navegador. Equivale a `.\iniciar.ps1 -Servicio`

El equipo debe estar encendido a la hora de cada publicación programada.

## En un servidor con dominio

Hace falta para ChatGPT, para Threads y para publicar con tu equipo apagado. Sirve cualquier VPS con Ubuntu 24.04 y 2 GB de memoria (4 GB si activas la IA local).

### Instalación automática

Al crear el servidor, pega esto en el campo *User data* o *Cloud config*. Cambia `CODIGO` por uno inventado de 16 letras y números o más: se pide una sola vez, para crear la contraseña.

```bash
#!/bin/bash
export CODIGO=CAMBIA-ESTO
export DOMINIO=
curl -fsSLo /root/px.sh https://raw.githubusercontent.com/jeffersonwin2018-bit/PublicadorX/claude/quirky-carson-cef9gy/deploy/servidor.sh
bash /root/px.sh
```

Tarda entre 5 y 15 minutos. Sin `DOMINIO`, la dirección es la IP con guiones: `203.0.113.7` → `https://203-0-113-7.sslip.io`. Sirve para entrar y probar; para conectar las redes conviene un dominio propio, porque cada red registra la dirección de retorno. Para ponerlo después o para actualizar, repite `DOMINIO=publica.tudominio.com bash /root/px.sh`.

Si algo falla, el registro está en `/var/log/cloud-init-output.log`.

### Gratis en Oracle Cloud

Condiciones consultadas en fuentes de terceros en diciembre de 2026: 2 CPU ARM y 12 GB sin coste. Confírmalas en la consola antes de crear nada.

**Con un solo comando.** Entra en la consola de Oracle, abre *Cloud Shell* (icono de terminal, arriba a la derecha) y pega:

```bash
curl -fsSLO https://raw.githubusercontent.com/jeffersonwin2018-bit/PublicadorX/claude/quirky-carson-cef9gy/deploy/oracle.sh && bash oracle.sh
```

Crea la red, abre los puertos 22, 80 y 443, crea el equipo gratuito y muestra el enlace y el código. Si ya hay otro servidor en la cuenta, no toca nada. Si no hay cupo, repítelo más tarde.

**A mano:**

1. Crea la cuenta. La región principal no se puede cambiar después.
2. *Compute → Instances → Create instance*. Imagen **Canonical Ubuntu 24.04**; forma **Ampere, VM.Standard.A1.Flex**, con **2 OCPU y 4 GB**.
3. Red: crea una VCN con subred pública y marca la dirección IPv4 pública. Guarda la clave SSH.
4. *Advanced options → Management → Cloud-init script*: pega el texto de «Instalación automática».
5. En la lista de seguridad de la subred, añade dos reglas de entrada desde `0.0.0.0/0`: TCP 80 y TCP 443. Sin ellas el enlace no abre.

- «Out of host capacity» significa que no quedan equipos gratuitos en esa región: prueba otro dominio de disponibilidad o más tarde.
- Oracle puede detener equipos gratuitos con poco uso durante 7 días. Pide 4 GB y no 12: el uso de memoria cuenta y así refleja lo que el programa necesita. No es una garantía: descarga copias con regularidad.

### Instalación manual

1. Apunta tu dominio a la IP del servidor y abre los puertos 80 y 443.
2. Copia el proyecto y crea la configuración:

```bash
cp .env.example .env
```

3. Edita `.env`: `PX_PUBLIC_URL=https://publica.tudominio.com`, `PX_DOMAIN=publica.tudominio.com`, `PX_TRUST_PROXY=1` y un `PX_SETUP_TOKEN` generado así:

```bash
openssl rand -hex 24
```

4. Arranca. Caddy obtiene y renueva el certificado HTTPS:

```bash
docker compose --profile web up -d --build
```

5. Abre tu dominio, crea la contraseña con el código de instalación, borra `PX_SETUP_TOKEN` de `.env` y repite el paso 4.
6. Añade en Google, Meta y TikTok las direcciones de retorno con tu dominio. Google exige un cliente de tipo **Aplicación web** para un dominio; el de escritorio solo sirve en local.

Protecciones activas: HTTPS obligatorio, cookie segura, código de instalación, límite de intentos, contenedor sin privilegios y de solo lectura, y puerto 8765 visible solo en el propio servidor. Usa una contraseña larga: es la única puerta.

### Mover tu instalación local al servidor

Con ambos detenidos, copia el contenido de `.data` al volumen:

```bash
docker run --rm -v "$PWD/.data:/origen:ro" -v publicadorx_datos:/data busybox sh -c "cp -a /origen/. /data/ && chown -R 10001:10001 /data"
```

## Conectar ChatGPT

1. En ChatGPT activa el modo desarrollador en los ajustes de aplicaciones y conectores. Su disponibilidad y las acciones de escritura dependen de tu plan.
2. Crea un conector con la dirección `https://publica.tudominio.com/mcp` y autenticación OAuth.
3. Entra en tu estudio, elige **un** sistema y los permisos.

Para retirar el acceso: **Integraciones y MCP → Revocar**. Cada conexión sirve para un solo sistema.

## Conectar Claude Code a un servidor remoto

El mismo comando de **Integraciones y MCP**, con tu dominio. `subir.py` usa `PX_MCP_URL=https://publica.tudominio.com/mcp/`.

## Copias

Cada día se guarda una copia de la base en `.data/backups` (se conservan 14). No incluye los videos ni `master.key`. **Guarda la carpeta de datos completa en otro disco**: sin `master.key` no se recuperan los permisos de las redes.

En Docker:

```bash
docker compose stop estudio
```

```bash
docker run --rm -v publicadorx_datos:/data:ro -v "$PWD:/copia" busybox tar czf /copia/publicadorx-datos.tgz -C /data .
```

```bash
docker compose start estudio
```

## Actualizar

```bash
git pull
```

Después reinicia `./iniciar.sh` o repite `docker compose up -d --build` (con `--profile web` en el servidor). Antes de migrar la base se guarda una copia. Para volver atrás, recupera el código anterior y restaura esa copia.

## Vigilancia

`/health` responde 200 si funcionan la base, la cola y el disco, y 503 si no. Docker ya lo consulta. Un servicio externo de avisos puede vigilar `https://tudominio/health`.

## Variables

| Variable | Para qué |
| --- | --- |
| `PX_DATA` | Carpeta de datos (`.data`) |
| `PX_PORT` | Puerto local (8765); cambiarlo cambia las direcciones de retorno |
| `PX_PUBLIC_URL` | Origen https en servidor |
| `PX_SETUP_TOKEN` | Código para crear la contraseña en servidor |
| `PX_TRUST_PROXY` | 1 si hay un proxy propio delante |
| `PX_MAX_UPLOAD_MB` | Tamaño máximo por archivo (1024) |
| `PX_WORKER` | 0 desactiva la cola en ese proceso |
| `PX_OAUTH_REDIRECT_HOSTS` | Dominios de retorno adicionales para asistentes |
