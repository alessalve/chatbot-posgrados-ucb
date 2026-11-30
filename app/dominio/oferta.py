"""Estado de la oferta de una convocatoria y lo que permite cada estado."""

from typing import Literal

EstadoOferta = Literal[
    "borrador",  # en preparación desde el panel: todavía no es pública
    "programada",
    "inscripciones_abiertas",
    "inscripciones_cerradas",
    "en_curso",
    "finalizada",
    "cancelada",
]

# Convocatorias que el chatbot ofrece a los interesados.
ESTADOS_VIGENTES: tuple[EstadoOferta, ...] = ("programada", "inscripciones_abiertas")

# Temas que solo tienen sentido mientras la inscripción está abierta.
TEMAS_DE_INSCRIPCION = frozenset({"pago_inicial", "inscripcion"})

MotivoNoDisponible = Literal["no_publicada", "cancelada", "finalizada", "inscripciones_cerradas"]


def motivo_no_disponible(estado: EstadoOferta, tema: str) -> MotivoNoDisponible | None:
    """Por qué no se puede responder un tema en este estado, o None si se puede.

    - Una convocatoria en borrador todavía no es pública: no responde nada.
    - Una convocatoria cancelada o finalizada no responde ningún tema.
    - Con la inscripción cerrada o el programa en curso, se sigue informando
      (fechas, módulos, docentes), pero no cómo inscribirse ni cuánto pagar.
    """
    if estado == "borrador":
        return "no_publicada"
    if estado == "cancelada" or estado == "finalizada":
        return estado
    if tema in TEMAS_DE_INSCRIPCION and estado in ("inscripciones_cerradas", "en_curso"):
        return "inscripciones_cerradas"
    return None
