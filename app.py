"""Punto de entrada: uvicorn app:app --host 127.0.0.1 --port 8765 --no-access-log"""

from publicadorx.web import app  # noqa: F401
