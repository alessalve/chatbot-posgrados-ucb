"""A quién se dirige a la persona cuando el chatbot no tiene la información.

Regla (decisión del 08/12/2026): el chatbot responde con los datos que tiene y, solo
si la consulta no coincide con ninguno, dice que esa información está fuera de su
alcance y entrega un contacto:
- el responsable académico de la carrera del programa, si la carrera lo tiene
  registrado (hoy, Ingeniería de Sistemas: Yanina Galaburda);
- si no, el coordinador de consultas del departamento (Willman García).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Contacto:
    nombre: str
    cargo: str  # «responsable de la carrera de …», «coordinador de consultas del departamento»
    telefono: str | None = None


CARGO_COORDINADOR = "coordinador de consultas del departamento"


def cargo_responsable(carrera: str | None) -> str:
    return f"responsable de la carrera de {carrera}" if carrera else "responsable académico de la carrera"


def elegir_contacto(
    carrera: str | None,
    responsable: str | None,
    responsable_telefono: str | None,
    coordinador: str | None,
    coordinador_telefono: str | None,
) -> Contacto | None:
    """El responsable académico de la carrera si existe; si no, el coordinador."""
    if responsable:
        return Contacto(responsable, cargo_responsable(carrera), responsable_telefono)
    if coordinador:
        return Contacto(coordinador, CARGO_COORDINADOR, coordinador_telefono)
    return None
