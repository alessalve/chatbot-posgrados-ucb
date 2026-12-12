"""Errores de escritura leves y sinónimos al reconocer el tema (después de la etapa 6).

Casos tomados de la prueba en vivo de la autora: «progrmas», «foyeto», «inscripcoin»,
«triptico», «catalogo» y «panfleto» no se reconocían.
"""

import pytest

from app.aplicacion.chat.interpretacion import detectar_temas, tema_por_regla
from app.aplicacion.chat.ortografia import clave_fonetica, corregir, corregir_palabra, distancia, vocabulario
from app.aplicacion.chat.temas import EJEMPLOS_TEMAS


@pytest.mark.parametrize(("escrita", "esperada"), [
    ("progrmas", "programas"),      # falta una letra
    ("foyeto", "folleto"),          # ll y suenan igual
    ("inscripcoin", "inscripcion"),  # dos letras intercambiadas
    ("inbersion", "inversion"),     # v y b suenan igual
    ("requicitos", "requisitos"),   # c y s suenan igual ante i
    ("titulasion", "titulacion"),
    ("modalidda", "modalidad"),
    ("gracais", "gracias"),
    ("broshure", "brochure"),
])
def test_corrige_errores_leves(escrita, esperada):
    assert corregir_palabra(escrita) == esperada


@pytest.mark.parametrize("palabra", [
    "hola", "pago",          # cortas: demasiadas vecinas, no se tocan
    "programas", "folleto",  # ya conocidas
    "ciberseguridad",        # lejos de todo: queda como está
])
def test_no_toca_palabras_cortas_conocidas_o_lejanas(palabra):
    assert corregir_palabra(palabra) == palabra


def test_el_vocabulario_sale_de_los_ejemplos_y_de_las_reglas():
    # Agregar un ejemplo o una palabra a una regla basta: no hay otra lista que mantener.
    assert {"folleto", "brochure", "triptico", "panfleto", "programas"} <= vocabulario()
    palabras_de_ejemplos = {p for f in EJEMPLOS_TEMAS["material"] for p in f.split()}
    assert {"tienen", "catálogo"} <= palabras_de_ejemplos and "catalogo" in vocabulario()


def test_clave_fonetica_y_distancia():
    assert clave_fonetica("folleto") == clave_fonetica("foyeto")
    assert clave_fonetica("inversion") == clave_fonetica("inbersion")
    assert distancia("inscripcoin", "inscripcion", 1) == 1
    assert distancia("abcdef", "uvwxyz", 2) == 3  # corta apenas supera el máximo


def test_corregir_devuelve_el_texto_sin_tildes_y_corregido():
    assert corregir("¿Tienen un FOYETO del Diplomado?") == "¿tienen un folleto del diplomado?"


@pytest.mark.parametrize("mensaje", ["triptico", "tríptico", "catalogo", "panfleto", "foyeto", "propaganda",
                                     "tienen un díptico?", "me pasas el broshure", "hay material informativo?",
                                     "quiero el volante del diplomado"])
def test_sinonimos_y_errores_del_material(mensaje):
    assert detectar_temas(SinEmbeddings(), mensaje, 0.7) == ["material"]


def test_catalogo_de_programas_es_la_oferta_no_un_archivo():
    assert tema_por_regla("tienen un catálogo de programas?") == "programas"


class SinEmbeddings:
    def puntuar(self, texto):
        return {}


class EmbeddingsQueSoloEntiendenBienEscrito:
    """Como el modelo real con «progrmas»: sin la palabra correcta no alcanza el umbral."""

    def __init__(self):
        self.textos = []

    def puntuar(self, texto):
        self.textos.append(texto)
        return {"programas": 0.87} if texto == "programas" else {"saludo": 0.7, "despedida": 0.68}


def test_los_embeddings_reciben_el_texto_corregido_como_segundo_intento():
    clasificador = EmbeddingsQueSoloEntiendenBienEscrito()
    assert detectar_temas(clasificador, "progrmas", 0.7) == ["programas"]
    assert clasificador.textos == ["progrmas", "programas"]


def test_lo_bien_escrito_no_pasa_por_el_segundo_intento():
    clasificador = EmbeddingsQueSoloEntiendenBienEscrito()
    assert detectar_temas(clasificador, "programas", 0.7) == ["programas"]
    assert clasificador.textos == ["programas"]


def test_lo_que_ya_reconocian_las_reglas_no_cambia():
    # «inscribirme» no está en el vocabulario, pero la regla ya la reconoce tal cual.
    assert tema_por_regla("cómo puedo inscribirme") == "inscripcion"
    assert detectar_temas(SinEmbeddings(), "cuánto cuesta el diplomado", 0.7) == ["inversion"]
