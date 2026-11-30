"""Pruebas de las reglas del dominio: sin base de datos, sin Ollama y sin dobles."""

import pytest

from app.dominio.academico import DatosModulo, RedaccionAcademica, revisar_redaccion
from app.dominio.conversacion import Conversacion
from app.dominio.inscripcion import PasoProcedimiento, pasos_del_perfil
from app.dominio.oferta import motivo_no_disponible

# --- Estado de la oferta -------------------------------------------------------------


@pytest.mark.parametrize(
    ("estado", "tema", "motivo"),
    [
        ("inscripciones_abiertas", "inscripcion", None),
        ("borrador", "fechas", "no_publicada"),  # en preparación: nada es público
        ("borrador", "inscripcion", "no_publicada"),
        ("programada", "pago_inicial", None),
        ("cancelada", "fechas", "cancelada"),
        ("finalizada", "malla", "finalizada"),
        ("inscripciones_cerradas", "inscripcion", "inscripciones_cerradas"),
        ("en_curso", "pago_inicial", "inscripciones_cerradas"),
        # Con la inscripción cerrada se sigue informando lo que no es inscribirse.
        ("inscripciones_cerradas", "docentes", None),
        ("en_curso", "fechas", None),
    ],
)
def test_motivo_no_disponible(estado, tema, motivo):
    assert motivo_no_disponible(estado, tema) == motivo


# --- Inscripción -----------------------------------------------------------------------


def test_un_paso_sin_perfiles_aplica_a_todos():
    general = PasoProcedimiento(1, "Completa el formulario.", [])
    titulacion = PasoProcedimiento(2, "Agenda la cita.", ["titulacion_diplomado"])

    assert pasos_del_perfil([general, titulacion], "alumni") == [general]
    assert pasos_del_perfil([general, titulacion], "titulacion_diplomado") == [general, titulacion]


# --- Conversación ----------------------------------------------------------------------


def test_la_conversacion_recuerda_y_resuelve_su_pregunta():
    conversacion = Conversacion(1)
    conversacion.preguntar("convocatoria", ["fechas"], "¿cuándo empieza?")

    assert conversacion.pendiente == "convocatoria"
    assert conversacion.resolver_pendiente() == (["fechas"], "¿cuándo empieza?")
    assert conversacion.pendiente is None
    assert conversacion.temas_pendientes == []
    assert conversacion.texto_pendiente is None


def test_sin_pregunta_pendiente_no_guarda_temas():
    # Misma invariante que el CHECK de la tabla conversaciones.
    with pytest.raises(ValueError):
        Conversacion(1, temas_pendientes=["fechas"])


# --- Verificación de la respuesta académica --------------------------------------------

MODULO = DatosModulo(1, "Fundamentos", "modulo", "Introduce la gestión de riesgos del software.")


def redaccion(**cambios):
    datos = dict(respaldada=True, modulo_orden=1, evidencia="la gestión de riesgos",
                 explicacion="Sí, verás gestión de riesgos.")
    return RedaccionAcademica(**{**datos, **cambios})


def test_acepta_una_cita_textual_del_modulo_entregado():
    assert revisar_redaccion(redaccion(), [MODULO]) == (MODULO, None)


@pytest.mark.parametrize(
    "cambios",
    [
        {"respaldada": False},
        {"modulo_orden": 9},
        {"evidencia": "pruebas de penetración"},
        {"explicacion": "  "},
    ],
)
def test_rechaza_una_redaccion_sin_respaldo(cambios):
    elegido, motivo = revisar_redaccion(redaccion(**cambios), [MODULO])
    assert elegido is None
    assert motivo
