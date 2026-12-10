"""Regla del contacto (08/12/2026): lo que el chat no tiene se consulta con el
responsable académico de la carrera si existe; si no, con el coordinador del departamento."""

from app.aplicacion.consultas.contacto import describir_contacto, fuera_de_alcance
from app.dominio.contacto import CARGO_COORDINADOR, Contacto, elegir_contacto


def test_con_responsable_academico_el_contacto_es_el_responsable():
    contacto = elegir_contacto("Ingeniería de Sistemas", "Yanina Galaburda", None, "Willman García", "+59170000000")
    assert contacto == Contacto("Yanina Galaburda", "responsable de la carrera de Ingeniería de Sistemas")


def test_sin_responsable_el_contacto_es_el_coordinador():
    contacto = elegir_contacto("Ingeniería Industrial", None, None, "Willman García", "+59170000000")
    assert contacto == Contacto("Willman García", CARGO_COORDINADOR, "+59170000000")


def test_sin_nadie_registrado_no_hay_contacto():
    assert elegir_contacto(None, None, None, None, None) is None


def test_texto_fuera_de_alcance():
    coordinador = Contacto("Willman García", CARGO_COORDINADOR, "+59170000000")
    assert describir_contacto(coordinador) == (
        "Willman García (coordinador de consultas del departamento, +591 70000000)"
    )
    assert fuera_de_alcance(coordinador) == (
        "Esa información está fuera de mi alcance. Puedes consultarla con "
        "Willman García (coordinador de consultas del departamento, +591 70000000)."
    )
    assert fuera_de_alcance(None).endswith("con la coordinación de posgrado.")
