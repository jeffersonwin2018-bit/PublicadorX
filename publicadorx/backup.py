"""Copias de la base. La clave maestra se guarda aparte: sin ella los tokens no se pueden leer."""

import sqlite3
import time

from .config import settings

KEEP = 14


def folder():
    path = settings.root / "backups"
    path.mkdir(mode=0o700, exist_ok=True)
    return path


def snapshot(label="manual"):
    target = folder() / f"studio-{time.strftime('%Y%m%d-%H%M%S')}-{label}.sqlite"
    source = sqlite3.connect(settings.root / "studio.sqlite", timeout=30)
    copy = sqlite3.connect(target)
    try:
        source.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("La copia no superó la comprobación de integridad.")
    finally:
        copy.close()
        source.close()
    target.chmod(0o600)
    # Solo rota las diarias; las manuales y las previas a migrar se conservan.
    for old in sorted(folder().glob("*-diaria.sqlite"))[:-KEEP]:
        old.unlink()
    return target


def listing():
    return [
        {"name": p.name, "size": p.stat().st_size, "at": p.stat().st_mtime}
        for p in sorted(
            folder().glob("*.sqlite"), key=lambda p: p.stat().st_mtime, reverse=True
        )
    ]
