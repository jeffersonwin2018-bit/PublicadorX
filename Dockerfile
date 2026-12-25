FROM python:3.12-slim-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 px \
 && install -d -o px -g px -m 700 /data

WORKDIR /srv
COPY requirements.txt requirements-ai.txt ./
# IA=1 añade OCR y transcripción local (unos 600 MB más).
ARG IA=0
RUN pip install --no-cache-dir -r requirements.txt \
 && if [ "$IA" = "1" ]; then pip install --no-cache-dir -r requirements-ai.txt; fi
COPY app.py subir.py meta-public.json ./
COPY publicadorx publicadorx
COPY web web
# El origen puede traer permisos restringidos; el proceso no corre como root.
RUN chmod -R a+rX /srv

ENV PX_DATA=/data PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HF_HOME=/data/modelos
USER px
VOLUME /data
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8765/health', timeout=4)"]
# Un solo proceso: la cola y el servidor MCP viven dentro.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8765", "--no-access-log"]
