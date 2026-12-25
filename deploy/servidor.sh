#!/bin/bash
# Instala PublicadorX en un servidor nuevo con Ubuntu 24.04 (2 GB de memoria; 4 GB con IA local).
# Pégalo en «User data» / «Cloud config» al crear el servidor, o ejecútalo como root.
# Repetirlo actualiza el programa y conserva los datos.

# Código para crear tu contraseña la primera vez. Invéntalo: 16 letras y números o más.
CODIGO="${CODIGO:-}"
# Tu dominio, ya apuntado a la IP del servidor. Vacío: usa una dirección gratuita basada en la IP.
DOMINIO="${DOMINIO:-}"

set -euo pipefail
DESTINO="${DESTINO:-/opt/publicadorx}"
REPO="${REPO:-https://github.com/jeffersonwin2018-bit/PublicadorX.git}"
export DEBIAN_FRONTEND=noninteractive HOME="${HOME:-/root}"

[ "$(id -u)" = 0 ] || { echo "Ejecútalo como root (sudo)."; exit 1; }
if [ -n "$CODIGO" ] && ! [[ "$CODIGO" =~ ^[A-Za-z0-9]{16,}$ ]]; then
  echo "CODIGO debe tener al menos 16 letras o números, sin espacios ni signos."; exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  # Un servidor recién creado puede estar instalando sus propias actualizaciones: se espera.
  apt-get -o DPkg::Lock::Timeout=600 update -q
  apt-get -o DPkg::Lock::Timeout=600 install -yq docker.io docker-compose-v2 docker-buildx git curl openssl
fi

if [ -d "$DESTINO/.git" ]; then
  git -C "$DESTINO" pull --ff-only
else
  git clone --depth 1 "$REPO" "$DESTINO"
fi
cd "$DESTINO"

previo() { [ -f .env ] && sed -n "s/^$1=//p" .env | tail -1 || true; }
DOMINIO="${DOMINIO:-$(previo PX_DOMAIN)}"
if [ -z "$DOMINIO" ]; then
  IP="$(curl -4fsS --max-time 15 https://api.ipify.org)"
  [[ "$IP" =~ ^[0-9.]+$ ]] || { echo "No se pudo averiguar la IP pública. Indica DOMINIO."; exit 1; }
  DOMINIO="${IP//./-}.sslip.io"
fi
CODIGO="${CODIGO:-$(previo PX_SETUP_TOKEN)}"
CODIGO="${CODIGO:-$(openssl rand -hex 16)}"
MEMORIA=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
IA="$(previo PX_IA)"
[ -n "$IA" ] || IA=$([ "$MEMORIA" -ge 3500 ] && echo 1 || echo 0)

umask 077
cat > .env <<FIN
PX_PUBLIC_URL=https://$DOMINIO
PX_DOMAIN=$DOMINIO
PX_SETUP_TOKEN=$CODIGO
PX_TRUST_PROXY=1
PX_IA=$IA
FIN
umask 022

docker compose --profile web up -d --build

for _ in $(seq 60); do
  if curl -fsS --max-time 5 http://127.0.0.1:8765/health >/dev/null 2>&1; then
    echo
    echo "PublicadorX está en marcha: https://$DOMINIO"
    echo "Código de instalación: guardado en $DESTINO/.env (PX_SETUP_TOKEN)"
    exit 0
  fi
  sleep 2
done
echo "El programa no respondió. Revisa: cd $DESTINO && docker compose logs estudio"
exit 1
