"""Almacén de archivos en la carpeta local `almacenamiento/` (fuera del repositorio y de
toda carpeta pública): implementa AlmacenArchivos.

- El nombre en disco es aleatorio (128 bits) y lo genera este adaptador: lo que escribió
  la persona nunca llega a una ruta del sistema de archivos.
- La carpeta y la extensión las fija el caso de uso con valores conocidos; aun así se
  comprueban aquí, y toda ruta se resuelve y se exige que quede dentro de la raíz.
- Se abre con el modo «x» (crear, nunca sobrescribir).
"""

import os
import re
import secrets
from pathlib import Path

CARPETA_VALIDA = re.compile(r"[a-z0-9_]+(/[a-z0-9_]+)*")
EXTENSIONES_VALIDAS = frozenset({"pdf", "png", "jpg"})


class AlmacenEnDisco:
    def __init__(self, raiz: Path):
        self.raiz = raiz.resolve()

    def _dentro(self, relativa: str) -> Path:
        ruta = (self.raiz / relativa).resolve()
        if not ruta.is_relative_to(self.raiz):
            raise ValueError("La ruta sale de la carpeta de almacenamiento.")
        return ruta

    def guardar(self, carpeta: str, extension: str, contenido: bytes) -> str:
        if not CARPETA_VALIDA.fullmatch(carpeta) or extension not in EXTENSIONES_VALIDAS:
            raise ValueError("Carpeta o extensión no admitida.")
        relativa = f"{carpeta}/{secrets.token_hex(16)}.{extension}"
        destino = self._dentro(relativa)
        destino.parent.mkdir(parents=True, exist_ok=True)
        with open(destino, "xb") as archivo:
            archivo.write(contenido)
            archivo.flush()
            os.fsync(archivo.fileno())  # en disco antes de que la base lo registre
        return relativa

    def descartar(self, ruta: str) -> None:
        self._dentro(ruta).unlink(missing_ok=True)

    def leer(self, ruta: str) -> bytes | None:
        archivo = self._dentro(ruta)
        return archivo.read_bytes() if archivo.is_file() else None
