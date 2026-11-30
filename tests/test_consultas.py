"""Pruebas del caso de uso de consultas directas (fecha de inicio y pago inicial).

El catálogo es un objeto falso: devuelve los datos que cada prueba prepara y
anota con qué argumentos fue llamado. Así se prueba solo la lógica del núcleo,
sin PostgreSQL ni Ollama.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.aplicacion.consultas.fecha_y_pago import atender_consulta
from app.aplicacion.formato import unir_opciones
from app.aplicacion.modelos import DatosConsulta
from app.aplicacion.respuestas import CIERRE

# Datos de la V5 tal como los devolvería el adaptador para el plan Regular.
V5_REGULAR = DatosConsulta(
    estado_oferta="inscripciones_abiertas",
    fecha_inicio=date(2026, 11, 24),
    planes_disponibles=["Regular", "Pronto pago"],
    plan="Regular",
    pago_inicial=Decimal("1000.00"),
    moneda="BOB",
    pago_requerido=True,
)

# Lo que devuelve el LEFT JOIN cuando ningún plan coincide con el nombre pedido.
V5_SIN_COINCIDENCIA = replace(
    V5_REGULAR, plan=None, pago_inicial=None, moneda=None, pago_requerido=None
)


class CatalogoFalso:
    def __init__(self, datos: DatosConsulta | None):
        self.datos = datos
        self.llamadas: list[tuple[int, str | None]] = []

    def buscar(self, convocatoria_id: int, plan_pago: str | None):
        self.llamadas.append((convocatoria_id, plan_pago))
        return self.datos


def consultar(datos, tema, plan_pago="Regular"):
    return atender_consulta(CatalogoFalso(datos), 1, tema, plan_pago)


# --- Fecha de inicio -------------------------------------------------------


def test_inicio_programado():
    r = consultar(V5_REGULAR, "inicio")
    assert r.estado == "respondida"
    assert r.respuesta == (
        "El inicio del diplomado está programado para el 24/11/2026.\n\n" + CIERRE
    )


def test_inicio_en_curso_usa_pasado():
    r = consultar(replace(V5_REGULAR, estado_oferta="en_curso"), "inicio")
    assert r.estado == "respondida"
    assert r.respuesta == "El diplomado inició el 24/11/2026.\n\n" + CIERRE


def test_inicio_sin_fecha():
    r = consultar(replace(V5_REGULAR, fecha_inicio=None), "inicio")
    assert r.estado == "informacion_insuficiente"


def test_inicio_no_envia_plan_al_catalogo():
    catalogo = CatalogoFalso(V5_REGULAR)
    atender_consulta(catalogo, 1, "inicio", "Regular")
    assert catalogo.llamadas == [(1, None)]


# --- Pago inicial ----------------------------------------------------------


def test_pago_inicial_regular():
    r = consultar(V5_REGULAR, "pago_inicial")
    assert r.estado == "respondida"
    assert r.respuesta == (
        "El pago inicial del plan Regular es de Bs 1.000,00. "
        "Este pago es un requisito para la inscripción.\n\n" + CIERRE
    )


def test_pago_inicial_pronto_pago():
    datos = replace(V5_REGULAR, plan="Pronto pago", pago_inicial=Decimal("3956.00"))
    r = consultar(datos, "pago_inicial", "Pronto pago")
    assert r.respuesta.startswith(
        "El pago inicial del plan Pronto pago es de Bs 3.956,00."
    )


def test_pago_inicial_usa_nombre_oficial_del_plan():
    # La persona escribió en minúsculas; la respuesta usa el nombre de la base.
    r = consultar(V5_REGULAR, "pago_inicial", "regular")
    assert "plan Regular" in r.respuesta
    assert "regular" not in r.respuesta


def test_plan_inexistente_lista_los_disponibles():
    r = consultar(V5_SIN_COINCIDENCIA, "pago_inicial", "Premium")
    assert r.estado == "plan_no_encontrado"
    assert r.respuesta == (
        "No encontré un plan de pago con ese nombre. "
        "Los planes disponibles son: Regular y Pronto pago.\n\n" + CIERRE
    )
    assert "Premium" not in r.respuesta


def test_convocatoria_sin_planes_cargados():
    datos = replace(V5_SIN_COINCIDENCIA, planes_disponibles=[])
    r = consultar(datos, "pago_inicial")
    assert r.estado == "informacion_insuficiente"


# --- Estado de la oferta ---------------------------------------------------


@pytest.mark.parametrize("estado", ["cancelada", "finalizada"])
@pytest.mark.parametrize("tema", ["inicio", "pago_inicial"])
def test_convocatoria_cancelada_o_finalizada_no_responde_datos(estado, tema):
    r = consultar(replace(V5_REGULAR, estado_oferta=estado), tema)
    assert r.estado == "convocatoria_no_disponible"
    assert "24/11/2026" not in r.respuesta
    assert "Bs" not in r.respuesta


@pytest.mark.parametrize("estado", ["inscripciones_cerradas", "en_curso"])
def test_sin_inscripciones_no_ofrece_pago_inicial(estado):
    r = consultar(replace(V5_REGULAR, estado_oferta=estado), "pago_inicial")
    assert r.estado == "convocatoria_no_disponible"
    assert r.respuesta.startswith(
        "Las inscripciones para esta versión del diplomado están cerradas."
    )


@pytest.mark.parametrize("estado", ["programada", "inscripciones_cerradas"])
def test_fecha_de_inicio_sigue_disponible(estado):
    r = consultar(replace(V5_REGULAR, estado_oferta=estado), "inicio")
    assert r.estado == "respondida"


def test_convocatoria_inexistente():
    assert consultar(None, "inicio") is None


# --- Auxiliares --------------------------------------------------------------


@pytest.mark.parametrize(
    ("opciones", "esperado"),
    [
        (["Regular"], "Regular"),
        (["Regular", "Pronto pago"], "Regular y Pronto pago"),
        (["A", "B", "C"], "A, B y C"),
    ],
)
def test_unir_opciones(opciones, esperado):
    assert unir_opciones(opciones) == esperado
