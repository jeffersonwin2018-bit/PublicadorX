"""Mantenimiento: python -m publicadorx <respaldar|restaurar|clave|estado>. Detén el servidor antes de restaurar."""

import argparse
import getpass
import secrets
import shutil
import sqlite3
import sys
import time

from . import backup, db as database, security
from .config import settings


def busy():
    """El trabajador renueva su arrendamiento cada pocos segundos mientras el servidor está en marcha."""
    with database.db() as c:
        row = c.execute("SELECT expires FROM lease").fetchone()
    return bool(row and row["expires"] > time.time())


def restore(path):
    source = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            sys.exit("La copia está dañada.")
        source.execute("SELECT 1 FROM brands")
        if (settings.root / "studio.sqlite").exists():
            if busy():
                sys.exit("El servidor está en marcha. Deténlo y espera 30 segundos.")
            print("Copia previa:", backup.snapshot("antes-de-restaurar"))
        target = sqlite3.connect(settings.root / "studio.sqlite")
        source.backup(target)
        target.close()
    finally:
        source.close()
    database.init()
    print("Base restaurada. Los envíos que estaban en curso se comprobarán con cada red al arrancar.")


def new_password():
    password = getpass.getpass("Contraseña nueva (mínimo 12 caracteres): ")
    if len(password) < 12 or password != getpass.getpass("Repítela: "):
        sys.exit("No coincide o es demasiado corta.")
    salt = secrets.token_bytes(16)
    with database.db(write=True) as c:
        c.execute(
            "INSERT OR REPLACE INTO owner VALUES(1,?,?)",
            (salt, security._derive(password, salt)),
        )
        c.execute("DELETE FROM sessions")
        security.audit("owner", "acceso.restablecer", c=c)
    print("Contraseña cambiada. Se cerraron todas las sesiones.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m publicadorx")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("respaldar", help="crea una copia de la base")
    sub.add_parser("restaurar", help="restaura una copia").add_argument("copia")
    sub.add_parser("clave", help="restablece la contraseña del propietario")
    sub.add_parser("estado", help="resumen de la instalación")
    args = parser.parse_args(argv)
    if args.command == "restaurar":
        return restore(args.copia)
    database.init()
    if args.command == "respaldar":
        print(backup.snapshot("manual"))
        print("Guarda aparte master.key: sin ella no se pueden leer los permisos.")
    elif args.command == "clave":
        new_password()
    else:
        with database.db() as c:
            for table in ("brands", "accounts", "videos", "posts"):
                total = c.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                print(f"{table}: {total}")
        print("Carpeta:", settings.root)
        print("Espacio libre (GiB):", shutil.disk_usage(settings.root).free // 1024**3)
        print("Servidor en marcha:", "sí" if busy() else "no")


if __name__ == "__main__":
    main()
