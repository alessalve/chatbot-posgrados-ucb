"""Decisiones del 09/12/2026 sobre las preguntas de contenido de los módulos.

- La búsqueda usa solo los módulos del programa elegido que tienen descripción.
- Toda respuesta de contenido entrega el contacto académico del programa (el
  responsable académico o, si no hay, el coordinador).
- Umbral de similitud 0,30 y como máximo dos módulos para Qwen.
- La pregunta llega limpia: sin la mención del programa ni el saludo; un saludo no
  tapa la pregunta y la pregunta hecha antes de elegir el programa se retoma.
"""

import pytest

from app.aplicacion.chat.atencion import CAPACIDADES
from app.aplicacion.chat.interpretacion import detectar_programas, quitar_mencion, tiene_consulta
from app.aplicacion.consultas.contacto import contacto_academico, fuera_de_alcance
from app.aplicacion.consultas.indice_modulos import IndiceModulos
from app.aplicacion.errores import GeneracionNoDisponible
from app.aplicacion.modelos import ConvocatoriaVigente
from app.aplicacion.respuestas import CIERRE
from app.configuracion import cargar_configuracion
from app.dominio.academico import DatosModulo
from tests.test_conversacion import CIBER, CONTACTO, DATOS, Catalogo, Generador, charlar, servicios

CONTACTO_ACADEMICO = contacto_academico(CONTACTO)


def test_el_contacto_academico_nombra_al_responsable():
    assert CONTACTO_ACADEMICO == (
        "Para consultas académicas más detalladas sobre los contenidos, puedes comunicarte "
        "con Yanina Galaburda (responsable de la carrera de Ingeniería de Sistemas)."
    )


def test_respuesta_de_qwen_lleva_el_contacto_academico():
    generador = Generador()
    (r,) = charlar(servicios(similitud=0.5, generador=generador), "veremos pentesting?")
    assert generador.llamado
    assert "Esto se aborda en el módulo 1, «Fundamentos»" in r.respuesta
    assert CONTACTO_ACADEMICO in r.respuesta
    assert r.respuesta.endswith(CIERRE)


def test_coincidencia_literal_lleva_el_contacto_academico():
    generador = Generador()
    (r,) = charlar(servicios(generador=generador), "¿veremos desarrollo seguro del software?")
    assert not generador.llamado  # la respuesta sale del índice, sin Qwen
    assert "Introduce el desarrollo seguro del software." in r.respuesta
    assert CONTACTO_ACADEMICO in r.respuesta


def test_sin_modulos_parecidos_es_fuera_de_alcance_con_contacto():
    (r,) = charlar(servicios(similitud=0.05), "recetas de cocina")
    assert fuera_de_alcance(CONTACTO) in r.respuesta
    assert CONTACTO_ACADEMICO not in r.respuesta  # un solo contacto, no dos


class SinDescripciones(Catalogo):
    def listar_modulos(self, convocatoria_id):
        return []  # el adaptador solo devuelve los módulos que tienen descripción


def test_programa_sin_descripciones_no_llama_a_los_modelos():
    generador = Generador()
    s = servicios(similitud=0.9, generador=generador)
    catalogo = SinDescripciones(s.oferta.vigentes)
    s = s.__class__(**{**vars(s), "academico": catalogo})
    (r,) = charlar(s, "¿veremos auditorías internas?")
    assert not generador.llamado
    assert fuera_de_alcance(CONTACTO) in r.respuesta


class GeneradorOcupado(Generador):
    def redactar(self, pregunta, fichas):
        raise GeneracionNoDisponible("La fila de generación está llena.")


def test_modelo_ocupado_tambien_da_el_contacto_academico():
    (r,) = charlar(servicios(similitud=0.5, generador=GeneradorOcupado()), "veremos pentesting?")
    assert "hay muchas consultas" in r.respuesta
    assert CONTACTO_ACADEMICO in r.respuesta


def test_modulo_con_descripcion_none_no_entra_al_indice():
    modulos = [
        DatosModulo(1, "Auditorías internas", "modulo", None),
        DatosModulo(2, "Gestión", "modulo", "Gestión de calidad."),
    ]
    assert IndiceModulos(modulos).buscar("auditorias internas") == []


def test_umbral_y_maximo_de_fichas_predeterminados(monkeypatch, tmp_path):
    # Una carpeta sin .env: rigen los valores predeterminados, calibrados el 09/12/2026.
    for nombre in ("RAG_UMBRAL_SIMILITUD", "RAG_MAXIMO_FICHAS"):
        monkeypatch.delenv(nombre, raising=False)
    for nombre in ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"):
        monkeypatch.setenv(nombre, "prueba")
    config = cargar_configuracion(tmp_path)
    assert (config.umbral_similitud, config.maximo_fichas) == (0.30, 2)


# --- La pregunta llega limpia al RAG (decisión del 09/12/2026) ----------------------------

ROBOTICA = ConvocatoriaVigente(5, "Diplomado en Automatización y Robótica Industrial", 3, "inscripciones_abiertas")
VIGENTES = [CIBER, DATOS, ROBOTICA]


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("quiero saber si en el diplomado de robótica se programa PLC", "quiero saber si se programa PLC"),
        ("Hola, en el diplomado de Ciberseguridad vamos a hacer pentesting?", "Hola, vamos a hacer pentesting?"),
        ("¿En el Diplomado en Ciberseguridad de Desarrollo y Operaciones veremos desarrollo seguro?",
         "¿veremos desarrollo seguro?"),
        ("Hola quiero saber el horario del diplomado de Ciberseguridad?", "Hola quiero saber el horario?"),
        # Una palabra del nombre suelta no es una mención: se conserva.
        ("¿veremos desarrollo seguro?", "¿veremos desarrollo seguro?"),
        # «programa» como verbo no es el tipo de programa.
        ("se programa PLC?", "se programa PLC?"),
    ],
)
def test_quitar_mencion_del_programa(texto, esperado):
    assert quitar_mencion(texto, detectar_programas(texto, VIGENTES)) == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("hola", False),
        ("Hola, buenas tardes", False),
        ("hola, ¿cómo está?", False),
        ("Hola, ¿vamos a hacer pentesting?", True),
        ("¿veremos Power BI?", True),
    ],
)
def test_tiene_consulta(texto, esperado):
    assert tiene_consulta(texto) == esperado


def test_un_saludo_no_tapa_la_pregunta_de_contenido():
    generador = Generador()
    (r,) = charlar(servicios(similitud=0.5, generador=generador), "Hola, ¿vamos a hacer pentesting?")
    assert generador.llamado
    assert r.temas == ["contenido"]
    assert r.respuesta.startswith("¡Hola! Esto se aborda en el módulo 1")
    assert CONTACTO_ACADEMICO in r.respuesta


def test_la_pregunta_de_contenido_se_retoma_al_elegir_el_programa():
    generador = Generador()
    s = servicios(vigentes=(CIBER, DATOS), similitud=0.5, generador=generador)
    lista, respuesta = charlar(s, "¿veremos pentesting?", "1")
    # La lista sin la presentación de capacidades: la persona ya preguntó algo.
    assert "Estos son nuestros programas de posgrado" in lista.respuesta
    assert CAPACIDADES not in lista.respuesta
    assert generador.llamado
    assert respuesta.temas == ["contenido"]
    assert respuesta.respuesta.startswith("Esto se aborda en el módulo 1")  # sin volver a saludar
    assert CONTACTO_ACADEMICO in respuesta.respuesta


def test_solo_saludar_y_elegir_presenta_el_programa():
    lista, respuesta = charlar(servicios(vigentes=(CIBER, DATOS)), "hola", "1")
    assert CAPACIDADES in lista.respuesta
    assert respuesta.temas == ["informacion_general"]
