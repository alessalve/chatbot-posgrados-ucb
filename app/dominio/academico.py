"""Contenido académico (módulos, diplomados, trabajo final) y la regla que decide si una
respuesta académica está respaldada."""

import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class DatosModulo:
    orden: int
    nombre: str
    tipo: str  # del catálogo tipos_contenido_academico: modulo, diplomado, trabajo_final
    descripcion: str | None


@dataclass(frozen=True)
class RedaccionAcademica:
    """Respuesta propuesta por el modelo de lenguaje, todavía sin verificar."""

    respaldada: bool
    modulo_orden: int
    evidencia: str
    explicacion: str


MINIMO_CARACTERES_EVIDENCIA = 15


def normalizar(texto: str) -> str:
    """Forma comparable de un texto: misma codificación Unicode, sin mayúsculas,
    con espacios simples y sin puntuación ni comillas en los extremos."""
    texto = unicodedata.normalize("NFC", texto).casefold()
    return " ".join(texto.split()).strip(" .,;:\"'«»“”")


def es_cita_textual(evidencia: str, descripcion: str) -> bool:
    cita = normalizar(evidencia)
    return len(cita) >= MINIMO_CARACTERES_EVIDENCIA and cita in normalizar(descripcion)


def revisar_redaccion(
    redaccion: RedaccionAcademica, modulos: list[DatosModulo]
) -> tuple[DatosModulo | None, str | None]:
    """Acepta la redacción solo si cita textualmente un módulo que se le entregó.

    Devuelve el módulo elegido y None, o None y el motivo del rechazo.
    """
    elegido = next((m for m in modulos if m.orden == redaccion.modulo_orden), None)
    if not redaccion.respaldada:
        return None, "el modelo indicó que las fichas no responden la pregunta"
    if elegido is None:
        return None, f"el modelo eligió una ficha que no se le entregó ({redaccion.modulo_orden})"
    if not es_cita_textual(redaccion.evidencia, elegido.descripcion or ""):
        return None, "la evidencia citada no aparece en la ficha"
    if not redaccion.explicacion.strip():
        return None, "la explicación llegó vacía"
    return elegido, None
