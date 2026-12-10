"""Pruebas del caso de uso de pasos y requisitos de inscripción, con los datos de la V5.

Desde la migración 13 los pasos de inscripción son institucionales (3, 5 y 6 de la V5)
y los de titulación vía diplomado son de la carrera (1, 2 y 4 en Sistemas).
"""

from dataclasses import replace
from decimal import Decimal

import pytest

from app.aplicacion.consultas.contacto import fuera_de_alcance
from app.aplicacion.consultas.inscripcion import (
    atender_inscripcion,
    completar_instruccion,
    resolver_requisitos,
)
from app.aplicacion.modelos import DatosInscripcion, PlanResumen
from app.aplicacion.respuestas import CIERRE
from app.dominio.contacto import CARGO_COORDINADOR, Contacto
from app.dominio.inscripcion import PasoProcedimiento, PerfilPostulante, RequisitoDocumento

PERFILES = [
    PerfilPostulante("titulacion_diplomado", "Titulación vía diplomado"),
    PerfilPostulante("alumni", "Alumni UCB"),
    PerfilPostulante("externo", "Profesional externo"),
    PerfilPostulante("corporativo", "Grupo corporativo"),
]

PASOS_INSTITUCIONALES = [
    PasoProcedimiento(3, "Completa el formulario de inscripción: {formulario}"),
    PasoProcedimiento(5, "El formulario te generará un QR para el pago inicial: {planes}."),
    PasoProcedimiento(6, "Realiza el pago y sube el comprobante en el formulario."),
]
PASOS_TITULACION_SISTEMAS = [
    PasoProcedimiento(
        1,
        "Verifica que solo te quede pendiente Taller de Grado 2. La responsable académica "
        "de la carrera, {responsable}, lo revisará.",
    ),
    PasoProcedimiento(
        2,
        "Agenda una cita con la dirección de la carrera de {carrera} ({director}): "
        "https://agenda.ejemplo/.",
    ),
    PasoProcedimiento(4, "Sube tu formulario de titulación vía diplomado autorizado."),
]

REQUISITOS = [
    RequisitoDocumento("Formulario digital de inscripción, debidamente llenado", None, False),
    RequisitoDocumento("Diploma Académico o Título en Provisión Nacional", "Escaneado en formato PDF", True),
    RequisitoDocumento("Documento de identidad", "Escaneado en formato PDF", True),
]

V5 = DatosInscripcion(
    estado_oferta="inscripciones_abiertas",
    perfiles=PERFILES,
    pasos=PASOS_INSTITUCIONALES,
    pasos_titulacion=PASOS_TITULACION_SISTEMAS,
    planes=[
        PlanResumen("Regular", Decimal("1000.00"), "BOB"),
    ],
    formulario="https://formulario.ejemplo/",
    carrera="Ingeniería de Sistemas",
    director="Wendoline Arteaga",
    responsable="Yanina Galaburda",
    coordinador="Coordinador de Prueba",
    coordinador_telefono="+59170000000",
    requisitos=REQUISITOS,
    normas="https://normas.ejemplo/",
    contacto=Contacto("Yanina Galaburda", "responsable de la carrera de Ingeniería de Sistemas"),
)
COORDINADOR = Contacto("Coordinador de Prueba", CARGO_COORDINADOR, "+59170000000")

# Un programa de una carrera que no cargó pasos de titulación vía diplomado ni tiene
# responsable académico: el contacto es el coordinador del departamento. La base no le
# ofrece el perfil de titulación vía diplomado (decisión del 09/12/2026).
INDUSTRIAL = replace(V5, carrera="Ingeniería Industrial", director=None, responsable=None, pasos_titulacion=[],
                     perfiles=PERFILES[1:], contacto=COORDINADOR)


class CatalogoFalso:
    def __init__(self, datos):
        self.datos = datos

    def buscar_inscripcion(self, convocatoria_id):
        return self.datos


def consultar(perfil, datos=V5):
    return atender_inscripcion(CatalogoFalso(datos), 1, perfil)


# --- Pasos según el perfil -----------------------------------------------------


def test_titulacion_intercala_los_pasos_de_la_carrera_con_los_institucionales():
    r = consultar("titulacion_diplomado")
    assert r.estado == "respondida"
    assert r.respuesta == (
        "Estos son los pasos para inscribirte con el perfil "
        "«Titulación vía diplomado»:\n\n"
        "1. Verifica que solo te quede pendiente Taller de Grado 2. La responsable "
        "académica de la carrera, Yanina Galaburda, lo revisará.\n"
        "2. Agenda una cita con la dirección de la carrera de Ingeniería de Sistemas "
        "(Wendoline Arteaga): https://agenda.ejemplo/.\n"
        "3. Completa el formulario de inscripción: https://formulario.ejemplo/\n"
        "4. Sube tu formulario de titulación vía diplomado autorizado.\n"
        "5. El formulario te generará un QR para el pago inicial: Bs 1.000,00 con el "
        "plan Regular.\n"
        "6. Realiza el pago y sube el comprobante en el formulario."
        "\n\n" + CIERRE
    )


@pytest.mark.parametrize("perfil", ["alumni", "externo", "corporativo"])
def test_otros_perfiles_solo_reciben_los_pasos_institucionales_renumerados(perfil):
    r = consultar(perfil)
    assert r.estado == "respondida"
    assert "1. Completa el formulario de inscripción" in r.respuesta
    assert "2. El formulario te generará un QR" in r.respuesta
    assert "3. Realiza el pago" in r.respuesta
    assert "Taller de Grado" not in r.respuesta
    assert "4." not in r.respuesta


def test_titulacion_sin_pasos_registrados_queda_fuera_de_alcance():
    # Ni los pasos institucionales: titularse con este programa no es una opción registrada.
    r = consultar("titulacion_diplomado", INDUSTRIAL)
    assert r.estado == "informacion_insuficiente"
    assert r.respuesta.startswith(fuera_de_alcance(COORDINADOR))
    assert "Completa el formulario" not in r.respuesta


def test_sin_pasos_de_titulacion_el_menu_no_la_ofrece():
    r = consultar(None, INDUSTRIAL)
    assert "Titulación vía diplomado" not in r.respuesta
    assert "1. Alumni UCB" in r.respuesta


def test_sin_ningun_contacto_la_titulacion_se_consulta_con_posgrado():
    r = consultar("titulacion_diplomado", replace(INDUSTRIAL, contacto=None))
    assert "Puedes consultarla con la coordinación de posgrado." in r.respuesta


def test_el_marcador_coordinador_se_completa_con_nombre_y_telefono():
    datos = replace(V5, pasos=[PasoProcedimiento(1, "Si tienes dudas, escribe a {coordinador}.")])
    r = consultar("alumni", datos)
    assert ("1. Si tienes dudas, escribe a Coordinador de Prueba (coordinador de consultas "
            "del departamento, +591 70000000).") in r.respuesta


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


def test_un_paso_con_un_dato_faltante_se_consulta_con_el_contacto():
    r = consultar("titulacion_diplomado", replace(V5, responsable=None, contacto=COORDINADOR))
    assert "1. Para este paso, consulta con Coordinador de Prueba" in r.respuesta
    assert "Taller de Grado" not in r.respuesta  # el paso no se muestra a medias
    assert "por confirmar" not in r.respuesta


def test_sin_planes_el_paso_del_pago_se_consulta_con_el_contacto():
    r = consultar("alumni", replace(V5, planes=[]))
    assert "2. Para este paso, consulta con Yanina Galaburda" in r.respuesta
    assert "por confirmar" not in r.respuesta


def test_convocatoria_sin_pasos_cargados():
    r = consultar("alumni", replace(V5, pasos=[]))
    assert r.estado == "informacion_insuficiente"
    assert fuera_de_alcance(V5.contacto) in r.respuesta


@pytest.mark.parametrize(
    "estado", ["cancelada", "finalizada", "inscripciones_cerradas", "en_curso"]
)
def test_sin_inscripciones_abiertas_no_muestra_pasos(estado):
    r = consultar("alumni", replace(V5, estado_oferta=estado))
    assert r.estado == "convocatoria_no_disponible"
    assert "formulario" not in r.respuesta


def test_convocatoria_inexistente():
    assert consultar("alumni", None) is None


# --- Requisitos ----------------------------------------------------------------


def test_requisitos_separados_segun_la_regla_de_indispensables():
    parte = resolver_requisitos(CatalogoFalso(V5), 1)
    assert parte.estado == "respondida"
    assert parte.texto == (
        "Para inscribirte necesitas estos documentos:\n\n"
        "Indispensables (sin ellos no se acepta la inscripción):\n"
        "• Diploma Académico o Título en Provisión Nacional (escaneado en formato PDF)\n"
        "• Documento de identidad (escaneado en formato PDF)\n\n"
        "También obligatorios, pero puedes entregarlos después:\n"
        "• Formulario digital de inscripción, debidamente llenado\n\n"
        "Formulario de inscripción: https://formulario.ejemplo/\n"
        "Normas Específicas de Postgrado, para firmar: https://normas.ejemplo/"
    )


def test_un_requisito_con_plazo_lo_indica():
    datos = replace(V5, requisitos=[RequisitoDocumento("Carta", None, False, "hasta el primer día de clases")])
    parte = resolver_requisitos(CatalogoFalso(datos), 1)
    assert "• Carta. Plazo: hasta el primer día de clases" in parte.texto
    assert "Indispensables" not in parte.texto


def test_sin_requisitos_cargados():
    parte = resolver_requisitos(CatalogoFalso(replace(V5, requisitos=[])), 1)
    assert parte.estado == "informacion_insuficiente"
    assert parte.texto == fuera_de_alcance(V5.contacto)


# --- Marcadores ----------------------------------------------------------------


def test_completar_instruccion_sin_marcadores_no_cambia_el_texto():
    assert completar_instruccion("Sube el comprobante.", {}) == "Sube el comprobante."


def test_completar_instruccion_reemplaza_varios_marcadores():
    texto = completar_instruccion("{carrera} ({director})", {"carrera": "Sistemas", "director": "W. A."})
    assert texto == "Sistemas (W. A.)"
