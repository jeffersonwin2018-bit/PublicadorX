"""Configuración por variables de entorno. No contiene secretos."""

import os
from pathlib import Path
from urllib.parse import urlsplit

BASE = Path(__file__).resolve().parent.parent
LOCAL_PORT = 8765


class Settings:
    def __init__(self, env=os.environ):
        self.root = Path(env.get("PX_DATA") or BASE / ".data").resolve()
        self.port = int(env.get("PX_PORT") or LOCAL_PORT)
        self.public_url = (env.get("PX_PUBLIC_URL") or "").strip().rstrip("/")
        self.setup_token = env.get("PX_SETUP_TOKEN") or ""
        self.worker = (env.get("PX_WORKER") or "1") != "0"
        self.max_upload = int(env.get("PX_MAX_UPLOAD_MB") or 1024) * 1024**2
        self.trust_proxy = (env.get("PX_TRUST_PROXY") or "0") == "1"
        if self.public_url:
            parts = urlsplit(self.public_url)
            if parts.scheme != "https" or not parts.hostname or parts.path:
                raise ValueError(
                    "PX_PUBLIC_URL debe ser un origen https sin ruta, por ejemplo https://publica.midominio.com"
                )

    @property
    def base_url(self):
        """Origen que abre el propietario y al que vuelven los proveedores OAuth."""
        return self.public_url or f"http://127.0.0.1:{self.port}"

    @property
    def secure(self):
        return self.base_url.startswith("https://")

    @property
    def hosts(self):
        hosts = ["127.0.0.1", "localhost", "testserver"]
        if self.public_url:
            hosts.append(urlsplit(self.public_url).hostname)
        return hosts

    def redirect(self, provider):
        # Meta solo exime a «localhost» en desarrollo; el middleware reenvía a 127.0.0.1.
        if provider == "youtube" or provider == "youtube_agent":
            return self.base_url + "/oauth/callback"
        if provider in ("meta", "threads") and not self.public_url:
            return f"http://localhost:{self.port}/oauth/{provider}"
        return f"{self.base_url}/oauth/{provider}"


settings = Settings()
