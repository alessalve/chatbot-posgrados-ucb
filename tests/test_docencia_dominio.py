"""Reglas de módulos y docentes (Python puro, sin base de datos)."""

import pytest

from app.dominio.docencia import DatosDocente, DatosModulo, normalizar_telefono
from app.dominio.errores import ReglaIncumplida


@pytest.mark.parametrize(("escrito", "guardado"), [
    ("71234567", "+59171234567"),
    ("7123 4567", "+59171234567"),
    ("591 71234567", "+59171234567"),
    ("+591 7123-4567", "+59171234567"),
    ("+54 9 11 0000 0000", "+5491100000000"),
    ("", None),
    ("   ", None),
])
def test_el_celular_queda_en_formato_internacional(escrito, guardado):
    assert normalizar_telefono(escrito) == guardado


@pytest.mark.parametrize("escrito", ["4123456", "41234567", "+0123456789", "celular", "+591 7123"])
def test_un_celular_mal_escrito_se_explica(escrito):
    with pytest.raises(ReglaIncumplida, match="8 dígitos"):
        normalizar_telefono(escrito)


def test_el_docente_necesita_nombre_y_se_limpian_los_espacios():
    with pytest.raises(ReglaIncumplida, match="nombre completo"):
        DatosDocente("   ").validados()
    assert DatosDocente("  Ing.  Ana   Pérez ", " ", "71234567").validados() == DatosDocente(
        "Ing. Ana Pérez", None, "+59171234567")


def test_el_modulo_necesita_nombre_y_tipo():
    with pytest.raises(ReglaIncumplida, match="nombre del módulo"):
        DatosModulo(" ", 1).validados()
    with pytest.raises(ReglaIncumplida, match="tipo de contenido"):
        DatosModulo("Redes", None).validados()


def test_la_descripcion_es_opcional_y_los_docentes_no_se_repiten():
    datos = DatosModulo(" Redes ", 1, "  ", (3, 1, 3)).validados()
    assert (datos.nombre, datos.descripcion, datos.docentes) == ("Redes", None, (3, 1))


def test_la_descripcion_tiene_un_largo_maximo():
    with pytest.raises(ReglaIncumplida, match="Descripción"):
        DatosModulo("Redes", 1, "x" * 4001).validados()
