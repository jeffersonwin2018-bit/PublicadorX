#!/bin/bash
# Crea en Oracle Cloud un servidor gratuito con PublicadorX: red, puertos, equipo e instalación.
# Se ejecuta en Cloud Shell, la terminal de la consola de Oracle. No pide ni guarda contraseñas.
# Si se corta o no hay cupo, repítelo: continúa donde quedó y no crea un segundo servidor.
set -euo pipefail

NOMBRE=publicadorx
FORMA=VM.Standard.A1.Flex
INTENTOS="${INTENTOS:-10}"
ESPERA="${ESPERA:-120}"
RAMA="https://raw.githubusercontent.com/jeffersonwin2018-bit/PublicadorX/claude/quirky-carson-cef9gy"
export OCI_CLI_SUPPRESS_FILE_PERMISSIONS_WARNING=True SUPPRESS_LABEL_WARNING=True

T="${OCI_TENANCY:?Abre esto en Cloud Shell, dentro de la consola de Oracle}"
# Los recursos gratuitos solo existen en la región principal.
R=$(oci iam region-subscription list --query 'data[?"is-home-region"]|[0]."region-name"' --raw-output)
# Oculta avisos normales de la herramienta; los errores se ven.
o() { oci --region "$R" "$@" 2> >(grep -vE 'Query returned empty|Action completed' >&2); }
id() { grep -E '^ocid1\.' || true; }
echo "Región: $R"

final() {
  local ip=""
  for _ in $(seq 40); do
    ip=$(o compute instance list-vnics --instance-id "$1" --query 'data[0]."public-ip"' --raw-output 2>/dev/null | grep -E '^[0-9.]+$' || true)
    [ -z "$ip" ] || break
    sleep "${PAUSA:-10}"
  done
  [ -n "$ip" ] || { echo "El servidor existe pero aún no tiene IP pública. Repite el comando en unos minutos."; exit 1; }
  echo
  echo "Servidor creado. Tu enlace, en unos 15 minutos:"
  echo "  https://${ip//./-}.sslip.io"
  [ -f ~/publicadorx-codigo.txt ] && echo "Código para crear tu contraseña (no lo compartas): $(cat ~/publicadorx-codigo.txt)"
  exit 0
}

VIVAS="(data||\`[]\`)[?\"lifecycle-state\"!='TERMINATED' && \"lifecycle-state\"!='TERMINATING']"
MIA=$(o compute instance list -c "$T" --all --query "$VIVAS|[?\"display-name\"=='$NOMBRE']|[0].id" --raw-output | id)
[ -z "$MIA" ] || final "$MIA"
OTRAS=$(o compute instance list -c "$T" --all --query "$VIVAS|[].\"display-name\"|join(', ', @)" --raw-output)
if [ -n "$OTRAS" ] && [ "$OTRAS" != None ] && [ "${CONTINUAR:-}" != 1 ]; then
  echo "Ya tienes servidores en esta cuenta: $OTRAS"
  echo "No creo otro para no pasar del límite gratuito. No se ha cambiado nada."
  exit 1
fi

echo "Preparando la red"
VCN=$(o network vcn list -c "$T" --display-name $NOMBRE --lifecycle-state AVAILABLE --query 'data[0].id' --raw-output | id)
[ -n "$VCN" ] || VCN=$(o network vcn create -c "$T" --display-name $NOMBRE --cidr-block 10.0.0.0/16 --wait-for-state AVAILABLE --query data.id --raw-output | id)
IGW=$(o network internet-gateway list -c "$T" --vcn-id "$VCN" --query 'data[0].id' --raw-output | id)
[ -n "$IGW" ] || IGW=$(o network internet-gateway create -c "$T" --vcn-id "$VCN" --display-name $NOMBRE --is-enabled true --wait-for-state AVAILABLE --query data.id --raw-output | id)
RT=$(o network vcn get --vcn-id "$VCN" --query 'data."default-route-table-id"' --raw-output)
SL=$(o network vcn get --vcn-id "$VCN" --query 'data."default-security-list-id"' --raw-output)
o network route-table update --rt-id "$RT" --force --route-rules "[{\"destination\":\"0.0.0.0/0\",\"destinationType\":\"CIDR_BLOCK\",\"networkEntityId\":\"$IGW\"}]" >/dev/null
regla() { echo "{\"protocol\":\"6\",\"source\":\"0.0.0.0/0\",\"tcpOptions\":{\"destinationPortRange\":{\"min\":$1,\"max\":$1}}}"; }
o network security-list update --security-list-id "$SL" --force \
  --ingress-security-rules "[$(regla 22),$(regla 80),$(regla 443)]" \
  --egress-security-rules '[{"protocol":"all","destination":"0.0.0.0/0"}]' >/dev/null
RED=$(o network subnet list -c "$T" --vcn-id "$VCN" --lifecycle-state AVAILABLE --query 'data[0].id' --raw-output | id)
[ -n "$RED" ] || RED=$(o network subnet create -c "$T" --vcn-id "$VCN" --display-name $NOMBRE --cidr-block 10.0.0.0/24 --wait-for-state AVAILABLE --query data.id --raw-output | id)

IMAGEN=$(o compute image list -c "$T" --operating-system "Canonical Ubuntu" --operating-system-version 24.04 --shape $FORMA --sort-by TIMECREATED --sort-order DESC --query 'data[0].id' --raw-output | id)
[ -n "$IMAGEN" ] || { echo "Oracle no ofrece Ubuntu 24.04 para $FORMA en $R."; exit 1; }

umask 077
mkdir -p ~/.ssh
[ -f ~/.ssh/$NOMBRE ] || ssh-keygen -q -t ed25519 -N '' -f ~/.ssh/$NOMBRE
[ -f ~/publicadorx-codigo.txt ] || openssl rand -hex 12 > ~/publicadorx-codigo.txt
INICIO=$(mktemp)
trap 'rm -f "$INICIO"' EXIT
cat > "$INICIO" <<FIN
#!/bin/bash
export CODIGO=$(cat ~/publicadorx-codigo.txt)
curl -fsSLo /root/px.sh --retry 10 --retry-all-errors $RAMA/deploy/servidor.sh
bash /root/px.sh
FIN

ZONAS=$(o iam availability-domain list -c "$T" --query 'data[].name|join(`" "`, @)' --raw-output)
for intento in $(seq "$INTENTOS"); do
  for zona in $ZONAS; do
    echo "Creando el servidor en $zona (intento $intento)"
    if SALIDA=$(o --no-retry compute instance launch -c "$T" --availability-domain "$zona" --display-name $NOMBRE \
      --shape $FORMA --shape-config '{"ocpus":2,"memoryInGBs":4}' --image-id "$IMAGEN" --boot-volume-size-in-gbs 100 \
      --subnet-id "$RED" --assign-public-ip true --ssh-authorized-keys-file ~/.ssh/$NOMBRE.pub --user-data-file "$INICIO" \
      --query data.id --raw-output 2>&1); then
      MIA=$(id <<<"$SALIDA")
      final "$MIA"
    fi
    if ! grep -qiE 'capacity|TooManyRequests' <<<"$SALIDA"; then
      echo "$SALIDA"; echo "Oracle rechazó la creación. Copia este mensaje sin datos personales."; exit 1
    fi
  done
  [ "$intento" = "$INTENTOS" ] || { echo "Sin cupo gratuito ahora. Reintento en $ESPERA s."; sleep "$ESPERA"; }
done
echo "No hay cupo gratuito en $R. Repite el comando más tarde; la red ya quedó lista."
exit 1
