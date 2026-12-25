#!/bin/sh
# Ejecuta los módulos de prueba en paralelo. Equivale a: python -m unittest
cd "$(dirname "$0")/.." || exit 1
python="${PYTHON:-.venv/bin/python}"
status=0; pids=""
for f in tests/test_*.py; do
  m=$(basename "$f" .py)
  "$python" -m unittest "tests.$m" >"/tmp/px-$m.log" 2>&1 & pids="$pids $!:$m"
done
for p in $pids; do
  if wait "${p%%:*}"; then echo "bien  ${p#*:}  $(grep '^Ran' "/tmp/px-${p#*:}.log")"
  else status=1; echo "FALLO ${p#*:}"; cat "/tmp/px-${p#*:}.log"; fi
done
exit $status
