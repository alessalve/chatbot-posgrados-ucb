"""Normalización de texto para comparar palabras sin importar mayúsculas ni tildes."""

import re
import unicodedata


def sin_tildes(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFD", texto.casefold())
    return "".join(c for c in descompuesto if unicodedata.category(c) != "Mn")


def palabras(texto: str) -> list[str]:
    return re.findall(r"\w+", sin_tildes(texto))
