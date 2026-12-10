"""Casos tomados de las respuestas marcadas en el piloto del 23/11/2026.

Cada prueba reproduce un mensaje real (sin datos personales) que el chatbot
respondió mal, o una variante cercana, y fija la respuesta corregida. Usan los
mismos dobles que test_conversacion.py: el clasificador falso no reconoce estos
mensajes, así que lo que se prueba son las reglas, no los embeddings.
"""

from dataclasses import replace

import pytest

from app.aplicacion.chat.atencion import NUMERO_SIN_OPCIONES
from app.aplicacion.chat.interpretacion import detectar_docentes, detectar_temas, tema_por_regla
from app.aplicacion.modelos import ModuloResumen
from tests.test_conversacion import (
    CIBER,
    Catalogo,
    Clasificador,
    Generador,
    charlar,
    ficha,
    servicios,
)

# --- Reglas por palabras clave -------------------------------------------------------


@pytest.mark.parametrize(
    ("mensaje", "tema"),
    [
        ("qué modalidad es el diplomado de ciberseguridad", "modalidad"),  # antes: malla
        ("el diplmado es virtual o presencial", "modalidad"),
        ("inscribirme con titulacion diplomado", "inscripcion"),  # antes: información general
        ("que requisitos hay para inscribirse", "requisitos"),  # requisitos gana a inscripción
        ("que perfil debo tener", "publico_objetivo"),
        ("que diplomado hay de sistemas", "programas"),  # antes: malla
        ("gracias, cuánto cuesta", "inversion"),  # inversión gana a despedida
        ("a qué cuenta deposito", "medios_pago"),
        ("cuando termina el diplomado", "fechas"),
        ("quiénes dictan el diplomado", "docentes"),
        ("cuál es el objetivo del diplomado", "objetivo"),
        ("cuál es el público objetivo", "publico_objetivo"),  # no es el objetivo del programa
        ("qué perfil de egreso tiene", "perfil_egreso"),  # no es público objetivo
        ("qué podré hacer al terminar", "perfil_egreso"),
        ("cuántas horas académicas son", "duracion"),
        ("qué documentos necesito", "requisitos"),
        ("voy a aprender pentesting", None),  # sin regla: decide el embedding
    ],
)
def test_reglas_por_palabras_clave(mensaje, tema):
    assert tema_por_regla(mensaje) == tema


def test_el_saludo_se_separa_antes_de_clasificar():
    assert detectar_temas(Clasificador(), "Hola, qué modalidad es el diplomado?", 0.7) == [
        "saludo",
        "modalidad",
    ]


class ClasificadorQueConfunde:
    """Simula lo que hacía EmbeddingGemma con textos cortos sin relación."""

    def puntuar(self, texto):
        return {"despedida": 0.74, "saludo": 0.73, "fechas": 0.2}


@pytest.mark.parametrize("mensaje", ["1", "galaburda", "wendoline arteaga"])
def test_saludo_y_despedida_no_se_aceptan_por_embeddings(mensaje):
    assert detectar_temas(ClasificadorQueConfunde(), mensaje, 0.7) == []


# --- Mensajes completos ------------------------------------------------------------------


def test_modalidad_con_saludo_y_nombre_del_programa():
    (r,) = charlar(servicios(), "Hola, qué modalidad es el diplomado de ciberseguridad?")
    assert r.temas == ["modalidad"]
    assert r.respuesta.startswith("¡Hola! La modalidad es virtual.")


@pytest.mark.parametrize(
    "mensaje",
    [
        "soy estudiante que se quiere titular con diplmado",
        "quiero titularme con el diplomado",
        "titulación con diplomado",
        "inscribirme con titulacion diplomado",
        "inscribirme con titulación via diplomado",
    ],
)
def test_mencionar_la_titulacion_da_los_pasos_de_ese_perfil(mensaje):
    (r,) = charlar(servicios(), mensaje)
    assert r.temas == ["inscripcion"]
    assert "con el perfil «Titulación vía diplomado»" in r.respuesta
    assert "Agenda la cita de titulación." in r.respuesta


def test_el_perfil_no_reemplaza_una_pregunta_concreta():
    (r,) = charlar(servicios(), "soy alumni, ¿cuánto cuesta?")
    assert r.temas == ["inversion"]
    (r,) = charlar(servicios(), "quiero titularme. ¿Cuándo empieza?")
    assert r.temas == ["fechas"]


class ClasificadorQueSeEquivoca:
    """Simula el error real: el embedding acercó «titularme» a otro tema."""

    def puntuar(self, texto):
        return {"publico_objetivo": 0.75}


def test_el_perfil_prevalece_sobre_un_tema_detectado_solo_por_embeddings():
    s = replace(servicios(), clasificador=ClasificadorQueSeEquivoca())
    (r,) = charlar(s, "quiero titularme con el diplomado")
    assert r.temas == ["inscripcion"]


def test_un_numero_suelto_no_es_una_despedida():
    generador = Generador()
    (r,) = charlar(servicios(generador=generador), "1")
    assert r.respuesta.startswith(NUMERO_SIN_OPCIONES)
    assert "Gracias por escribirnos" not in r.respuesta
    assert not generador.llamado


def test_el_numero_sigue_eligiendo_cuando_hay_una_lista_abierta():
    *_, r = charlar(servicios(), "¿cómo me inscribo?", "2")
    assert "con el perfil «Alumni UCB»" in r.respuesta


class CatalogoConDocentes(Catalogo):
    def buscar_ficha(self, convocatoria_id):
        return replace(
            ficha(CIBER),
            modulos=[
                ModuloResumen(1, "Fundamentos", "modulo", ["Ismael Antonio Delgado Huanca"]),
                ModuloResumen(6, "Trabajo final", "trabajo_final", ["Yanina Anatolievna Galaburda"]),
            ],
        )


def test_un_apellido_de_docente_dice_que_dicta():
    s = replace(servicios(), oferta=CatalogoConDocentes([CIBER]))
    (r,) = charlar(s, "galaburda")
    assert r.temas == ["docentes"]
    assert r.respuesta.startswith("Yanina Anatolievna Galaburda dicta el «Trabajo final».")


def test_detectar_docentes_ignora_nombres_cortos():
    f = CatalogoConDocentes([CIBER]).buscar_ficha(1)
    assert detectar_docentes("¿quién es el docente de fundamentos?", f) == []
    assert detectar_docentes("el profe delgado", f) == ["Ismael Antonio Delgado Huanca"]


def test_a_quien_esta_dirigido_muestra_el_publico_y_los_perfiles():
    s = replace(servicios(), oferta=_con_publico())
    (r,) = charlar(s, "que perfil debo tener")
    assert r.temas == ["publico_objetivo"]
    assert "Público al que está dirigido: Profesionales de Ingeniería de Sistemas." in r.respuesta
    assert "• Titulación vía diplomado" in r.respuesta


def _con_publico():
    class ConPublico(Catalogo):
        def buscar_ficha(self, convocatoria_id):
            return replace(ficha(CIBER), publico_objetivo="Profesionales de Ingeniería de Sistemas.")

    return ConPublico([CIBER])


def test_que_programas_hay():
    (r,) = charlar(servicios(), "que diplomado hay de sistemas")
    assert r.temas == ["programas"]
    assert r.respuesta.startswith(
        "Estos son nuestros programas de posgrado:\n"
        "1. Diplomado en Ciberseguridad de Desarrollo y Operaciones (5.ª versión) · inscripciones abiertas"
    )
