"""Pruebas del caso de uso de pasos de inscripción, con los datos de la V5."""

from dataclasses import replace
from decimal import Decimal

import pytest

from app.aplicacion.consultas.inscripcion import (
    POR_CONFIRMAR,
    atender_inscripcion,
    completar_instruccion,
)
from app.aplicacion.modelos import DatosInscripcion, PlanResumen
from app.aplicacion.respuestas import CIERRE
from app.dominio.inscripcion import PasoProcedimiento, PerfilPostulante

PERFILES = [
    PerfilPostulante("titulacion_diplomado", "Titulación vía diplomado"),
    PerfilPostulante("alumni", "Alumni UCB"),
    PerfilPostulante("externo", "Profesional externo"),
    PerfilPostulante("corporativo", "Grupo corporativo"),
]

SOLO_TITULACION = ["titulacion_diplomado"]
PASOS_V5 = [
    PasoProcedimiento(1, "Verifica que solo te quede pendiente Taller de Grado 2.", SOLO_TITULACION),
    PasoProcedimiento(
        2,
        "Agenda una cita con la dirección de la carrera de {carrera} ({director}): {agenda}.",
        SOLO_TITULACION,
    ),
    PasoProcedimiento(3, "Completa el formulario de inscripción: {formulario}", []),
    PasoProcedimiento(4, "Sube tu formulario de titulación vía diplomado autorizado.", SOLO_TITULACION),
    PasoProcedimiento(5, "El formulario te generará un QR para el pago inicial: {planes}.", []),
    PasoProcedimiento(6, "Realiza el pago y sube el comprobante en el formulario.", []),
]

V5 = DatosInscripcion(
    estado_oferta="inscripciones_abiertas",
    perfiles=PERFILES,
    pasos=PASOS_V5,
    planes=[
        PlanResumen("Regular", Decimal("1000.00"), "BOB"),
        PlanResumen("Pronto pago", Decimal("3956.00"), "BOB"),
    ],
    formulario="https://formulario.ejemplo/",
    carrera="Ingeniería de Sistemas",
    director="Wendoline Arteaga",
    agenda="https://agenda.ejemplo/",
)


class CatalogoFalso:
    def __init__(self, datos):
        self.datos = datos

    def buscar_inscripcion(self, convocatoria_id):
        return self.datos


def consultar(perfil, datos=V5):
    return atender_inscripcion(CatalogoFalso(datos), 1, perfil)


# --- Pasos según el perfil -----------------------------------------------------


def test_titulacion_recibe_los_seis_pasos_completos():
    r = consultar("titulacion_diplomado")
    assert r.estado == "respondida"
    assert r.respuesta == (
        "Estos son los pasos para inscribirte con el perfil "
        "«Titulación vía diplomado»:\n\n"
        "1. Verifica que solo te quede pendiente Taller de Grado 2.\n"
        "2. Agenda una cita con la dirección de la carrera de Ingeniería de Sistemas "
        "(Wendoline Arteaga): https://agenda.ejemplo/.\n"
        "3. Completa el formulario de inscripción: https://formulario.ejemplo/\n"
        "4. Sube tu formulario de titulación vía diplomado autorizado.\n"
        "5. El formulario te generará un QR para el pago inicial: Bs 1.000,00 con el "
        "plan Regular o Bs 3.956,00 con el plan Pronto pago.\n"
        "6. Realiza el pago y sube el comprobante en el formulario."
        "\n\n" + CIERRE
    )


@pytest.mark.parametrize("perfil", ["alumni", "externo", "corporativo"])
def test_otros_perfiles_solo_reciben_los_pasos_comunes_renumerados(perfil):
    r = consultar(perfil)
    assert r.estado == "respondida"
    assert "1. Completa el formulario de inscripción" in r.respuesta
    assert "2. El formulario te generará un QR" in r.respuesta
    assert "3. Realiza el pago" in r.respuesta
    assert "Taller de Grado" not in r.respuesta
    assert "4." not in r.respuesta


# --- Perfil faltante o desconocido ---------------------------------------------


@pytest.mark.parametrize("perfil", [None, "", "estudiante", "Titulacion_Diplomado"])
def test_sin_perfil_valido_pide_aclaracion_con_el_menu(perfil):
    r = consultar(perfil)
    assert r.estado == "aclaracion_requerida"
    assert r.respuesta == (
        "Para indicarte los pasos, ¿cómo te vas a inscribir?\n"
        "1. Titulación vía diplomado\n"
        "2. Alumni UCB\n"
        "3. Profesional externo\n"
        "4. Grupo corporativo"
    )
    assert CIERRE not in r.respuesta  # la aclaración ya termina en pregunta


# --- Datos faltantes y estado de la convocatoria -------------------------------


def test_dato_no_cargado_se_muestra_por_confirmar():
    r = consultar("titulacion_diplomado", replace(V5, agenda=None))
    assert f"(Wendoline Arteaga): {POR_CONFIRMAR}." in r.respuesta


def test_sin_planes_el_monto_queda_por_confirmar():
    r = consultar("alumni", replace(V5, planes=[]))
    assert f"QR para el pago inicial: {POR_CONFIRMAR}." in r.respuesta


def test_convocatoria_sin_pasos_cargados():
    r = consultar("alumni", replace(V5, pasos=[]))
    assert r.estado == "informacion_insuficiente"


@pytest.mark.parametrize(
    "estado", ["cancelada", "finalizada", "inscripciones_cerradas", "en_curso"]
)
def test_sin_inscripciones_abiertas_no_muestra_pasos(estado):
    r = consultar("alumni", replace(V5, estado_oferta=estado))
    assert r.estado == "convocatoria_no_disponible"
    assert "formulario" not in r.respuesta


def test_convocatoria_inexistente():
    assert consultar("alumni", None) is None


# --- Marcadores -------------------------------------------------------------------


def test_completar_instruccion_sin_marcadores_no_cambia_el_texto():
    assert completar_instruccion("Sube el comprobante.", {}) == "Sube el comprobante."


def test_completar_instruccion_reemplaza_varios_marcadores():
    texto = completar_instruccion("{carrera} ({director})", {"carrera": "Sistemas", "director": "W. A."})
    assert texto == "Sistemas (W. A.)"
