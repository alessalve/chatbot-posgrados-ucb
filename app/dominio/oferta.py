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

# Convocatorias que el chatbot presenta a los interesados, cada una con su estado
# (decisión del 08/12/2026). Solo las de inscripciones abiertas dan toda la
# información; las demás, la información básica (ver TEMAS_BASICOS).
ESTADOS_VIGENTES: tuple[EstadoOferta, ...] = (
    "programada",
    "inscripciones_abiertas",
    "inscripciones_cerradas",
    "en_curso",
)

ETIQUETAS_ESTADO: dict[EstadoOferta, str] = {
    "programada": "próximamente",
    "inscripciones_abiertas": "inscripciones abiertas",
    "inscripciones_cerradas": "inscripciones cerradas",
    "en_curso": "en curso",
}

# Lo que se responde de un programa que no tiene las inscripciones abiertas: lo que
# describe el programa, no cómo inscribirse, cuánto cuesta ni cuándo son las clases.
TEMAS_BASICOS = frozenset({
    "informacion_general", "objetivo", "perfil_egreso", "publico_objetivo", "malla", "duracion",
    "contenido", "certificado", "titulacion", "programas", "atencion_humana", "material",
    "registrar_interes", "despedida",
})


def informacion_completa(estado: EstadoOferta) -> bool:
    return estado == "inscripciones_abiertas"


def tema_permitido(estado: EstadoOferta, tema: str) -> bool:
    """Con inscripciones abiertas se responde todo; si no, solo lo básico."""
    return informacion_completa(estado) or tema in TEMAS_BASICOS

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
