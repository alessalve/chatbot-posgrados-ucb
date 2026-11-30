"""Pruebas del caso de uso académico (RAG) con buscador y generador falsos.

Aquí no se prueba si Qwen redacta bien: eso se evalúa con evaluacion/evaluar_rag.py.
Se prueba lo que decide el núcleo: qué fichas recibe el modelo, cuándo se acepta
su respuesta y cómo se presenta.
"""

import unicodedata

import pytest

from app.aplicacion.consultas.academica import (
    FUERA_DE_ALCANCE,
    SIN_EVIDENCIA,
    SIN_PREGUNTA,
    atender_consulta_academica,
)
from app.aplicacion.modelos import Candidato
from app.aplicacion.respuestas import CIERRE
from app.dominio.academico import DatosModulo, RedaccionAcademica, es_cita_textual

FUNDAMENTOS = DatosModulo(
    1,
    "Fundamentos de Seguridad en el Ciclo de Desarrollo de Software",
    "modulo",
    "Introduce la gestión de riesgos y las prácticas de desarrollo seguro a lo largo "
    "del ciclo de vida del software.",
)
PENTESTING = DatosModulo(
    2,
    "Pruebas de Penetración",
    "modulo",
    "Aborda la evaluación de seguridad en entornos autorizados y la comunicación de "
    "hallazgos para su corrección.",
)
WEB = DatosModulo(
    4,
    "Seguridad en Aplicaciones Web",
    "modulo",
    "Aborda el desarrollo seguro de aplicaciones web y la prevención de "
    "vulnerabilidades comunes.",
)
DEVSECOPS = DatosModulo(
    5,
    "Seguridad en Desarrollo y Operaciones",
    "modulo",
    "Explica cómo integrar controles de seguridad y automatizar verificaciones durante "
    "el desarrollo, el despliegue y la operación.",
)
TRABAJO_FINAL = DatosModulo(
    6,
    "Trabajo final",
    "trabajo_final",
    "Integra lo aprendido en el diplomado mediante una monografía.",
)
MODULOS = [FUNDAMENTOS, PENTESTING, WEB, DEVSECOPS, TRABAJO_FINAL]

RESPUESTA_WEB = RedaccionAcademica(
    respaldada=True,
    modulo_orden=4,
    evidencia="el desarrollo seguro de aplicaciones web y la prevención de vulnerabilidades comunes",
    explicacion="Aprenderás a desarrollar aplicaciones web seguras y a prevenir vulnerabilidades comunes.",
)


class CatalogoFalso:
    def __init__(self, estado="inscripciones_abiertas", modulos=MODULOS):
        self.estado = estado
        self.modulos = modulos

    def estado_convocatoria(self, convocatoria_id):
        return self.estado

    def buscar_modulo(self, convocatoria_id, orden):
        return next((m for m in self.modulos if m.orden == orden), None)

    def listar_modulos(self, convocatoria_id):
        return self.modulos


class BuscadorFalso:
    """Devuelve las similitudes que cada prueba indica, por número de módulo."""

    def __init__(self, similitudes: dict[int, float]):
        self.similitudes = similitudes
        self.llamado = False

    def ordenar(self, pregunta, modulos):
        self.llamado = True
        candidatos = [Candidato(m, self.similitudes.get(m.orden, 0.0)) for m in modulos]
        return sorted(candidatos, key=lambda c: c.similitud, reverse=True)


class GeneradorFalso:
    """Devuelve una redacción fija y anota qué fichas recibió."""

    def __init__(self, redaccion: RedaccionAcademica = RESPUESTA_WEB):
        self.redaccion = redaccion
        self.fichas_recibidas: list[int] | None = None

    def redactar(self, pregunta, fichas):
        self.fichas_recibidas = [f.orden for f in fichas]
        return self.redaccion


SIMILITUDES_WEB = {4: 0.40, 5: 0.29, 2: 0.25, 1: 0.21, 6: 0.10}


def consultar(
    pregunta="¿Voy a aprender a proteger sitios web?",
    *,
    catalogo=None,
    buscador=None,
    generador=None,
    orden=None,
):
    return atender_consulta_academica(
        catalogo or CatalogoFalso(),
        generador or GeneradorFalso(),
        1,
        orden,
        pregunta,
        buscador=buscador or BuscadorFalso(SIMILITUDES_WEB),
        umbral_similitud=0.20,
        maximo_fichas=3,
    )


# --- Respuesta respaldada ----------------------------------------------------


def test_respuesta_con_titulo_oficial_saludo_y_cierre():
    r = consultar()
    assert r.estado == "respondida"
    assert r.respuesta == (
        "Esto se aborda en el módulo 4, «Seguridad en Aplicaciones Web». "
        "Aprenderás a desarrollar aplicaciones web seguras y a prevenir "
        "vulnerabilidades comunes.\n\n" + CIERRE
    )


def test_trabajo_final_se_presenta_sin_numero_de_modulo():
    generador = GeneradorFalso(
        RedaccionAcademica(True, 6, "mediante una monografía", "Elaborarás una monografía.")
    )
    r = consultar("¿hay que hacer una monografía?", buscador=BuscadorFalso({6: 0.48}), generador=generador)
    assert r.respuesta.startswith("Esto corresponde al «Trabajo final» del diplomado.")


# --- Recuperación: qué fichas recibe el modelo -------------------------------


def test_modelo_recibe_solo_fichas_sobre_el_umbral_y_hasta_el_maximo():
    generador = GeneradorFalso()
    consultar(generador=generador)
    # 4, 5, 2 y 1 superan 0,20, pero el máximo es 3; el 6 (0,10) queda fuera.
    assert generador.fichas_recibidas == [4, 5, 2]


def test_sin_fichas_sobre_el_umbral_no_se_llama_al_modelo():
    generador = GeneradorFalso()
    r = consultar(
        "¿hay estacionamiento en la universidad?",
        buscador=BuscadorFalso({2: 0.09, 6: 0.05}),
        generador=generador,
    )
    assert r.estado == "informacion_insuficiente"
    assert r.respuesta == f"{FUERA_DE_ALCANCE}\n\n{CIERRE}"
    assert generador.fichas_recibidas is None


def test_con_orden_explicito_no_se_usa_el_buscador():
    buscador, generador = BuscadorFalso(SIMILITUDES_WEB), GeneradorFalso()
    r = consultar(orden=4, buscador=buscador, generador=generador)
    assert r.estado == "respondida"
    assert buscador.llamado is False
    assert generador.fichas_recibidas == [4]


def test_orden_inexistente():
    r = consultar(orden=99)
    assert r.respuesta == f"{FUERA_DE_ALCANCE}\n\n{CIERRE}"


# --- Verificación de la respuesta del modelo ---------------------------------


def test_modelo_indica_que_no_hay_evidencia():
    generador = GeneradorFalso(RedaccionAcademica(False, 0, "", ""))
    r = consultar("¿Qué herramientas de análisis estático enseñan?", generador=generador)
    assert r.estado == "informacion_insuficiente"
    assert r.respuesta == f"{SIN_EVIDENCIA}\n\n{CIERRE}"


def test_evidencia_inventada_se_rechaza():
    # El modelo dice que está respaldado, pero cita algo que la ficha no dice.
    generador = GeneradorFalso(
        RedaccionAcademica(
            True, 5, "herramientas de análisis estático y dinámico en CI/CD", "Usarás SAST y DAST."
        )
    )
    r = consultar(generador=generador)
    assert r.estado == "informacion_insuficiente"
    assert "SAST" not in r.respuesta


def test_modelo_elige_una_ficha_que_no_recibio():
    generador = GeneradorFalso(
        RedaccionAcademica(True, 3, RESPUESTA_WEB.evidencia, RESPUESTA_WEB.explicacion)
    )
    assert consultar(generador=generador).estado == "informacion_insuficiente"


def test_explicacion_vacia_se_rechaza():
    generador = GeneradorFalso(RedaccionAcademica(True, 4, RESPUESTA_WEB.evidencia, "  "))
    assert consultar(generador=generador).estado == "informacion_insuficiente"


@pytest.mark.parametrize(
    "evidencia",
    [
        "la prevención de vulnerabilidades comunes",  # fragmento exacto
        "La prevención de vulnerabilidades comunes.",  # mayúscula y punto final
        "«la prevención de  vulnerabilidades comunes»",  # comillas y doble espacio
        unicodedata.normalize("NFD", "la prevención de vulnerabilidades comunes"),  # ó descompuesta
    ],
)
def test_cita_textual_tolera_diferencias_de_forma(evidencia):
    assert es_cita_textual(evidencia, WEB.descripcion)


@pytest.mark.parametrize(
    "evidencia",
    [
        "seguridad",  # demasiado corta para sustentar algo
        "la prevención de vulnerabilidades críticas",  # cambia el contenido
        "",
    ],
)
def test_cita_textual_rechaza_lo_que_no_esta_en_la_ficha(evidencia):
    assert not es_cita_textual(evidencia, WEB.descripcion)


# --- Convocatoria y pregunta -------------------------------------------------


def test_convocatoria_inexistente():
    assert consultar(catalogo=CatalogoFalso(estado=None)) is None


@pytest.mark.parametrize("estado", ["cancelada", "finalizada"])
def test_convocatoria_no_disponible_no_llama_al_modelo(estado):
    generador = GeneradorFalso()
    r = consultar(catalogo=CatalogoFalso(estado=estado), generador=generador)
    assert r.estado == "convocatoria_no_disponible"
    assert r.respuesta.endswith(CIERRE)
    assert generador.fichas_recibidas is None


@pytest.mark.parametrize("estado", ["programada", "inscripciones_cerradas", "en_curso"])
def test_contenidos_se_responden_aunque_no_haya_inscripciones(estado):
    assert consultar(catalogo=CatalogoFalso(estado=estado)).estado == "respondida"


def test_pregunta_solo_con_signos():
    r = consultar("¿?")
    assert r.respuesta == f"{SIN_PREGUNTA}\n\n{CIERRE}"
