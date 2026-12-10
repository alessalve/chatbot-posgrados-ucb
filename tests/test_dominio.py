"""Pruebas de las reglas del dominio: sin base de datos, sin Ollama y sin dobles."""

from datetime import timedelta

import pytest

from app.dominio.academico import DatosModulo, RedaccionAcademica, revisar_redaccion
from app.dominio.conversacion import VIGENCIA_CONTEXTO, Conversacion
from app.dominio.inscripcion import (
    PasoProcedimiento,
    RequisitoDocumento,
    pasos_del_perfil,
    requisitos_por_condicion,
)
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


def test_solo_quien_se_titula_sigue_los_pasos_de_su_carrera():
    formulario = PasoProcedimiento(3, "Completa el formulario.")
    pago = PasoProcedimiento(5, "Paga.")
    cita = PasoProcedimiento(2, "Agenda la cita.")
    subir = PasoProcedimiento(4, "Sube el formulario autorizado.")

    assert pasos_del_perfil([formulario, pago], [cita, subir], "alumni") == [formulario, pago]
    # Se intercalan por su número de orden.
    assert pasos_del_perfil([formulario, pago], [cita, subir], "titulacion_diplomado") == [
        cita, formulario, subir, pago,
    ]


def test_con_el_mismo_orden_va_primero_el_paso_de_la_carrera():
    institucional = PasoProcedimiento(3, "Completa el formulario.")
    carrera = PasoProcedimiento(3, "Pide la autorización.")
    assert pasos_del_perfil([institucional], [carrera], "titulacion_diplomado") == [carrera, institucional]


def test_requisitos_indispensables_y_los_que_pueden_entregarse_despues():
    diploma = RequisitoDocumento("Diploma", None, True)
    normas = RequisitoDocumento("Normas firmadas", None, False)
    assert requisitos_por_condicion([normas, diploma]) == ([diploma], [normas])


# --- Conversación ----------------------------------------------------------------------


def test_la_conversacion_recuerda_y_resuelve_su_pregunta():
    conversacion = Conversacion(1)
    conversacion.preguntar("convocatoria", ["fechas"], "¿cuándo empieza?")

    assert conversacion.pendiente == "convocatoria"
    assert conversacion.resolver_pendiente() == (["fechas"], "¿cuándo empieza?")
    assert conversacion.pendiente is None
    assert conversacion.temas_pendientes == []
    assert conversacion.texto_pendiente is None


def test_olvidar_el_contexto_conserva_a_la_persona():
    conversacion = Conversacion(1, convocatoria_id=5, perfil="alumni", interesado_id=9)
    conversacion.preguntar("perfil", ["inscripcion"], "¿cómo me inscribo?")

    conversacion.olvidar_contexto()

    assert (conversacion.convocatoria_id, conversacion.perfil, conversacion.pendiente) == (None, None, None)
    assert conversacion.temas_pendientes == [] and conversacion.texto_pendiente is None
    assert conversacion.interesado_id == 9


def test_el_contexto_dura_24_horas():
    assert VIGENCIA_CONTEXTO == timedelta(hours=24)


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
