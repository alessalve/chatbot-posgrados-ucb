"""Reglas de las personas interesadas, su seguimiento y su inscripción (etapa 7)."""

from datetime import UTC, date, datetime

import pytest

from app.dominio.errores import ReglaIncumplida
from app.dominio.interesados import (
    ZONA_BOLIVIA,
    DatosPersona,
    DatosSeguimiento,
    leer_estado,
    leer_si_no,
    mismo_texto,
    momento_de_confirmacion,
)


def test_una_persona_se_limpia_y_el_celular_queda_internacional():
    datos = DatosPersona("  Ana   María ", "7000 0099", " Pérez ", "Ana.Perez@Ejemplo.COM", " Bolivia ").validados()
    assert datos == DatosPersona("Ana María", "+59170000099", "Pérez", "ana.perez@ejemplo.com", "Bolivia")


@pytest.mark.parametrize(("datos", "mensaje"), [
    (DatosPersona("", "70000099"), "Escribe el nombre"),
    (DatosPersona("Ana", ""), "Escribe el celular"),
    (DatosPersona("Ana", "123"), "8 dígitos"),
    (DatosPersona("Ana", "70000099", correo="ana@"), "nombre@dominio"),
    (DatosPersona("Ana" * 100, "70000099"), "hasta 200"),
])
def test_datos_de_persona_invalidos(datos, mensaje):
    with pytest.raises(ReglaIncumplida, match=mensaje):
        datos.validados()


def test_seguimiento():
    assert DatosSeguimiento("contactado", "  Llamar el lunes  ").validados() == DatosSeguimiento(
        "contactado", "Llamar el lunes")
    with pytest.raises(ReglaIncumplida, match="nuevo, contactado o descartado"):
        DatosSeguimiento("inscrito").validados()
    with pytest.raises(ReglaIncumplida, match="hasta 2000"):
        DatosSeguimiento("nuevo", "x" * 2001).validados()


AHORA = datetime(2026, 12, 12, 15, 30, tzinfo=UTC)  # 11:30 en Bolivia


def test_la_inscripcion_de_hoy_lleva_la_hora_exacta_y_una_pasada_el_mediodia():
    assert momento_de_confirmacion(None, AHORA) == AHORA
    assert momento_de_confirmacion(date(2026, 12, 12), AHORA) == AHORA
    assert momento_de_confirmacion(date(2026, 12, 1), AHORA) == datetime(2026, 12, 1, 12, tzinfo=ZONA_BOLIVIA)


def test_la_inscripcion_no_puede_tener_fecha_futura():
    with pytest.raises(ReglaIncumplida, match="no puede ser futura"):
        momento_de_confirmacion(date(2026, 12, 13), AHORA)


def test_hoy_se_cuenta_en_la_hora_de_bolivia():
    # 02:00 UTC del 13 son las 22:00 del 12 en Bolivia: «hoy» todavía es el 12.
    noche = datetime(2026, 12, 13, 2, 0, tzinfo=UTC)
    assert momento_de_confirmacion(date(2026, 12, 12), noche) == noche


@pytest.mark.parametrize(("texto", "valor"), [("sí", True), ("Si", True), ("X", True), ("no", False), ("", False),
                                              (None, False), ("NO", False)])
def test_si_o_no(texto, valor):
    assert leer_si_no(texto, "Inscripción") is valor


def test_si_o_no_invalido():
    with pytest.raises(ReglaIncumplida, match="«sí» o «no»"):
        leer_si_no("quizás", "Inscripción confirmada")


@pytest.mark.parametrize(("texto", "codigo"), [("Contactado", "contactado"), ("DESCARTADO", "descartado"),
                                               ("nuevo", "nuevo"), ("", "nuevo"), (None, "nuevo")])
def test_estado_del_interes(texto, codigo):
    assert leer_estado(texto) == codigo


def test_estado_invalido():
    with pytest.raises(ReglaIncumplida, match="Nuevo, Contactado o Descartado"):
        leer_estado("Inscrito")


def test_mismo_texto_ignora_mayusculas_tildes_y_espacios():
    assert mismo_texto("ana  pérez", "Ana Perez")
    assert not mismo_texto("Ana", "Ana María")
    assert mismo_texto(None, "")
