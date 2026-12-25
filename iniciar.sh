#!/usr/bin/env bash
# Instala lo necesario la primera vez y abre el estudio.
#   ./iniciar.sh             arranca en esta ventana
#   ./iniciar.sh --ia        añade OCR y transcripción local
#   ./iniciar.sh --servicio  arranca solo con el equipo (systemd)
set -euo pipefail
cd "$(dirname "$0")"

for tool in ffmpeg ffprobe; do
  command -v "$tool" >/dev/null || { echo "Falta $tool. En Ubuntu: sudo apt install ffmpeg"; exit 1; }
done
if [ ! -x .venv/bin/python ]; then
  python=$(command -v python3.12 || command -v python3)
  "$python" -c 'import sys; sys.exit(sys.version_info < (3, 12))' || { echo "Se necesita Python 3.12 o posterior."; exit 1; }
  "$python" -m venv .venv
fi
if ! cmp -s requirements.txt .venv/instalado.txt; then
  .venv/bin/python -m pip install -q -r requirements.txt
  cp requirements.txt .venv/instalado.txt
fi
case "${1:-}" in
  --ia) .venv/bin/python -m pip install -q -r requirements-ai.txt ;;
  --servicio)
    dir="$HOME/.config/systemd/user"
    mkdir -p "$dir"
    sed "s|__RUTA__|$PWD|g" deploy/publicadorx.service >"$dir/publicadorx.service"
    systemctl --user daemon-reload
    systemctl --user enable --now publicadorx
    echo "Listo: http://127.0.0.1:8765. Para que arranque sin iniciar sesión: sudo loginctl enable-linger $USER"
    exit ;;
esac
echo "Abre http://127.0.0.1:8765"
exec .venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port "${PX_PORT:-8765}" --no-access-log
