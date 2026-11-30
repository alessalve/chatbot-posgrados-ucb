"""Respuesta sobre descuentos: informa el porcentaje y sus condiciones según el
perfil de la persona, sin calcular el monto final (decisión del 30/11/2026)."""

from dataclasses import replace
from decimal import Decimal

from app.aplicacion.consultas.ficha import AVISO_MONTO, DESCUENTOS_POR_CONFIRMAR, describir_descuentos
from app.aplicacion.formato import formatear_porcentaje
from app.aplicacion.modelos import Descuento
from tests.test_conversacion import CIBER, Catalogo, charlar, ficha, servicios

ALUMNI = Descuento("Descuento alumni", "alumni", "Alumni UCB", Decimal("10.00"), False, None, None)
GRUPO = Descuento("Descuento corporativo", "corporativo", "Grupo corporativo", Decimal("12.50"), True, 3,
                  "Las personas deben inscribirse juntas.")


def con_descuentos(*descuentos):
    return replace(ficha(CIBER), descuentos=list(descuentos))


def test_formato_de_porcentaje():
    assert formatear_porcentaje(Decimal("10.00")) == "10 %"
    assert formatear_porcentaje(Decimal("12.50")) == "12,5 %"


def test_sin_descuentos_cargados_sigue_por_confirmar():
    parte = describir_descuentos(ficha(CIBER), "alumni")
    assert parte.estado == "informacion_insuficiente"
    assert parte.texto == DESCUENTOS_POR_CONFIRMAR


def test_con_perfil_conocido_muestra_solo_los_suyos():
    parte = describir_descuentos(con_descuentos(ALUMNI, GRUPO), "alumni")
    assert parte.texto == (
        "Con el perfil «Alumni UCB» tienes estos descuentos:\n"
        f"• Descuento alumni: 10 % de descuento.\n{AVISO_MONTO}"
    )


def test_sin_perfil_muestra_todos_con_su_perfil_y_condiciones():
    texto = describir_descuentos(con_descuentos(ALUMNI, GRUPO), None).texto
    assert "• Alumni UCB, descuento alumni: 10 % de descuento." in texto
    assert ("• Grupo corporativo, descuento corporativo: 12,5 % de descuento, para grupos de al menos "
            "3 personas. Las personas deben inscribirse juntas.") in texto
    assert texto.endswith(AVISO_MONTO)  # nunca calcula el monto


def test_perfil_sin_descuento_lo_dice_y_muestra_los_vigentes():
    texto = describir_descuentos(con_descuentos(GRUPO), "externo").texto
    assert texto.startswith("No hay descuentos registrados para tu perfil.")
    assert "Grupo corporativo" in texto


class CatalogoConDescuentos(Catalogo):
    def buscar_ficha(self, convocatoria_id):
        return con_descuentos(ALUMNI, GRUPO)


def test_en_el_chat_el_perfil_mencionado_filtra_los_descuentos():
    s = replace(servicios(), oferta=CatalogoConDescuentos([CIBER]))
    (r,) = charlar(s, "soy egresado de la UCB, ¿hay descuentos?")
    assert r.temas == ["descuentos"]
    assert "Con el perfil «Alumni UCB»" in r.respuesta
    assert "corporativo" not in r.respuesta
