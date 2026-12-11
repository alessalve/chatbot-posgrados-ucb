"""Reglas de las convocatorias: datos, estados y lo que falta para publicar."""

from datetime import date

import pytest

from app.dominio.convocatorias import (
    TRANSICIONES,
    DatosConvocatoria,
    DatosPrograma,
    EstadoActual,
    exigir_transicion,
    exigir_version_editable,
    faltantes,
)
from app.dominio.errores import ReglaIncumplida
from app.dominio.oferta import ESTADOS_VIGENTES

COMPLETA = DatosConvocatoria(
    6, "Cochabamba", modalidad="virtual", fecha_inicio=date(2027, 7, 5), fecha_fin=date(2027, 12, 20),
    horario="Lunes y miércoles de 19:00 a 22:00", objetivo="Formar profesionales en ciberseguridad.")


def actual(estado="borrador", datos=COMPLETA, plan=True, modulos=6) -> EstadoActual:
    return EstadoActual(estado, datos, plan, modulos)


# --- Datos ------------------------------------------------------------------------------------


def test_los_textos_vacios_quedan_sin_dato_y_la_modalidad_en_minusculas():
    datos = DatosConvocatoria(1, "  Cochabamba ", modalidad="Híbrida", objetivo="   ", horario=" ").validados()
    assert (datos.sede, datos.modalidad, datos.objetivo, datos.horario) == ("Cochabamba", "híbrida", None, None)


@pytest.mark.parametrize(("datos", "mensaje"), [
    (DatosConvocatoria(None, "Cochabamba"), "versión"),
    (DatosConvocatoria(0, "Cochabamba"), "versión"),
    (DatosConvocatoria(1, "  "), "sede"),
    (DatosConvocatoria(1, "Cochabamba", modalidad="a distancia"), "modalidad"),
    (DatosConvocatoria(1, "Cochabamba", fecha_inicio=date(2027, 2, 1), fecha_fin=date(2027, 1, 1)), "anterior"),
    (DatosConvocatoria(1, "Cochabamba", horas_academicas=0), "horas"),
    (DatosConvocatoria(1, "Cochabamba", objetivo="x" * 4001), "4000"),
])
def test_datos_invalidos(datos, mensaje):
    with pytest.raises(ReglaIncumplida, match=mensaje):
        datos.validados()


def test_un_programa_necesita_nombre_y_tipo():
    with pytest.raises(ReglaIncumplida, match="nombre"):
        DatosPrograma("  ", 1, 1).validados()
    with pytest.raises(ReglaIncumplida, match="tipo"):
        DatosPrograma("Diplomado en Redes", None, 1).validados()
    assert DatosPrograma("  Diplomado   en Redes ", 1, None).validados().nombre == "Diplomado en Redes"


# --- Máquina de estados ---------------------------------------------------------------------------


def test_los_estados_finales_no_cambian():
    assert TRANSICIONES["finalizada"] == () and TRANSICIONES["cancelada"] == ()


def test_todo_estado_publicado_puede_cancelarse_antes_de_finalizar():
    for estado in ESTADOS_VIGENTES:
        assert "cancelada" in TRANSICIONES[estado]


def test_un_borrador_no_se_cancela_se_elimina():
    assert "cancelada" not in TRANSICIONES["borrador"]


@pytest.mark.parametrize(("origen", "destino"), [
    ("borrador", "en_curso"), ("programada", "borrador"), ("en_curso", "inscripciones_abiertas"),
    ("finalizada", "en_curso"), ("cancelada", "inscripciones_abiertas"),
])
def test_saltos_no_permitidos(origen, destino):
    with pytest.raises(ReglaIncumplida, match="no puede pasar"):
        exigir_transicion(actual(origen), destino)


def test_una_convocatoria_completa_puede_abrir_inscripciones():
    exigir_transicion(actual("borrador"), "inscripciones_abiertas")
    exigir_transicion(actual("programada"), "inscripciones_abiertas")


# --- Lo que falta -------------------------------------------------------------------------------------


def test_para_ser_publica_alcanza_con_objetivo_y_modalidad():
    minima = DatosConvocatoria(6, "Cochabamba", modalidad="virtual", objetivo="Formar…")
    assert faltantes(actual(datos=minima, plan=False, modulos=0), "programada") == []


def test_para_abrir_inscripciones_se_lista_todo_lo_que_falta():
    vacia = DatosConvocatoria(6, "Cochabamba")
    assert faltantes(actual(datos=vacia, plan=False, modulos=0), "inscripciones_abiertas") == [
        "el objetivo del programa", "la modalidad", "la fecha de inicio", "la fecha de conclusión",
        "el horario", "el plan de pago", "al menos un módulo en el contenido académico"]


def test_el_grupo_de_whatsapp_todavia_no_se_exige():
    # Decisión del 11/12/2026: se agrega a la lista en la etapa 6.
    assert not any("WhatsApp" in f for f in faltantes(actual(), "inscripciones_abiertas"))


def test_el_mensaje_de_error_dice_que_falta():
    with pytest.raises(ReglaIncumplida, match="falta: el plan de pago."):
        exigir_transicion(actual(plan=False), "inscripciones_abiertas")


def test_cerrar_o_cancelar_no_exige_datos():
    assert faltantes(actual("inscripciones_abiertas", DatosConvocatoria(6, "Cochabamba")), "cancelada") == []


def test_la_version_solo_cambia_en_borrador():
    exigir_version_editable("borrador", 5, 6)
    exigir_version_editable("inscripciones_abiertas", 5, 5)
    with pytest.raises(ReglaIncumplida, match="borrador"):
        exigir_version_editable("programada", 5, 6)
