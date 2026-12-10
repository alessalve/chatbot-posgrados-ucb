"""Respuesta sobre descuentos: informa el porcentaje y sus condiciones según el
perfil de la persona, sin calcular el monto final (decisión del 30/11/2026) ni
agregar avisos sobre quién lo confirma (08/12/2026)."""

from dataclasses import replace
from decimal import Decimal

import pytest

from app.aplicacion.chat.interpretacion import detectar_perfil, detectar_temas
from app.aplicacion.consultas.contacto import fuera_de_alcance
from app.aplicacion.consultas.ficha import describir_descuentos
from app.aplicacion.formato import formatear_porcentaje
from app.aplicacion.modelos import Descuento
from tests.test_conversacion import CIBER, Catalogo, charlar, ficha, servicios
from tests.test_conversacion import CONTADO as DESCUENTO_CONTADO

# Desde la migración 24 el descuento es nombre, porcentaje y una descripción literal.
SE_SUMA_AL_CONTADO = "Se puede sumar al descuento del pago al contado."
ALUMNI = Descuento("Descuento alumni", "alumni", "Alumni UCB", Decimal("10.00"))
GRUPO = Descuento("Descuento corporativo", "corporativo", "Grupo corporativo", Decimal("12.50"),
                  "Para grupos de al menos 3 personas. Las personas deben inscribirse juntas.")


PERSONAL = Descuento("Descuento docente/administrativo UCB", "personal_ucb", "Docente o administrativo UCB",
                     Decimal("20.00"), SE_SUMA_AL_CONTADO)
# El pago al contado es un descuento más, que se informa tal como está en la base
# (migración 20): sin calcular el monto.
CONTADO = ("• Pago al contado: 8 % de descuento, para todos los perfiles. "
           "El pago debe ser realizado antes del primer día de clases.")


def con_descuentos(*descuentos):
    return replace(ficha(CIBER), descuentos=[DESCUENTO_CONTADO, *descuentos])


def sin_contado(*descuentos):
    return replace(ficha(CIBER), descuentos=list(descuentos))


def test_formato_de_porcentaje():
    assert formatear_porcentaje(Decimal("10.00")) == "10 %"
    assert formatear_porcentaje(Decimal("12.50")) == "12,5 %"


def test_sin_descuentos_ni_pago_al_contado_da_el_contacto():
    ficha_sin = sin_contado()
    parte = describir_descuentos(ficha_sin, "alumni")
    assert parte.estado == "informacion_insuficiente"
    assert parte.texto == fuera_de_alcance(ficha_sin.contacto)


def test_con_perfil_conocido_muestra_solo_los_suyos():
    parte = describir_descuentos(con_descuentos(ALUMNI, GRUPO), "alumni")
    assert parte.texto == (
        "Con el perfil «Alumni UCB» tienes estos descuentos:\n"
        f"{CONTADO}\n"
        "• Descuento alumni: 10 % de descuento."
    )


def test_solo_con_pago_al_contado_responde_el_descuento_por_pronto_pago():
    parte = describir_descuentos(con_descuentos(), None)
    assert parte.estado == "respondida"
    assert CONTADO in parte.texto
    assert not parte.texto.startswith("No hay descuentos")


@pytest.mark.parametrize(
    ("pregunta", "esperado", "no_esperado"),
    [
        ("¿hay descuento para administrativos?", "Descuento docente/administrativo UCB: 20 %", "Descuento alumni"),
        ("¿tienen descuento para docentes de la universidad?", "Descuento docente/administrativo UCB", "Descuento alumni"),
        ("¿hay descuento para exalumnos?", "Descuento alumni: 10 %", "docente/administrativo"),
        ("¿hay descuento por pronto pago?", "Pago al contado: 8 %", "Descuento alumni"),
    ],
)
def test_se_responde_el_descuento_por_el_que_se_pregunta(pregunta, esperado, no_esperado):
    # Decisión del 09/12/2026: si alguien pregunta por el descuento de un perfil, se
    # responde con ese; si pregunta por el pronto pago, con el del pago al contado.
    s = servicios()
    s.oferta.buscar_ficha = lambda _id: con_descuentos(ALUMNI, GRUPO, PERSONAL)
    (r,) = charlar(s, pregunta)
    assert r.temas == ["descuentos"]
    assert esperado in r.respuesta
    assert no_esperado not in r.respuesta


def test_descuento_acumulable_lo_dice():
    texto = describir_descuentos(con_descuentos(PERSONAL), "personal_ucb").texto
    assert f"• Descuento docente/administrativo UCB: 20 % de descuento. {SE_SUMA_AL_CONTADO}" in texto
    assert "Bs" not in texto  # nunca calcula el monto


def test_perfiles_de_la_tabla_de_descuentos():
    assert detectar_perfil("soy docente de la UCB") == "personal_ucb"
    assert detectar_perfil("trabajo en la Universidad Católica") == "personal_ucb"
    assert detectar_perfil("soy administrativa de la ucb, ¿hay descuento?") == "personal_ucb"
    assert detectar_perfil("hay descuento para exalumnos?") == "alumni"
    assert detectar_perfil("somos ex alumnos") == "alumni"
    assert detectar_perfil("somos 6 de la misma empresa") == "corporativo"
    assert detectar_perfil("somos 6") == "corporativo"
    assert detectar_perfil("soy docente de colegio") is None


def test_sin_perfil_muestra_todos_con_su_perfil_y_condiciones():
    texto = describir_descuentos(con_descuentos(ALUMNI, GRUPO), None).texto
    assert "• Descuento alumni (perfil «Alumni UCB»): 10 % de descuento." in texto
    assert ("• Descuento corporativo (perfil «Grupo corporativo»): 12,5 % de descuento. Para grupos de al menos "
            "3 personas. Las personas deben inscribirse juntas.") in texto
    assert "Bs" not in texto and "confirma" not in texto  # sin montos ni avisos


def test_perfil_sin_descuento_lo_dice_y_muestra_los_vigentes():
    texto = describir_descuentos(con_descuentos(GRUPO), "externo").texto
    assert texto.startswith("Tu perfil no tiene un descuento propio.")
    assert "Grupo corporativo" in texto


class CatalogoConDescuentos(Catalogo):
    def buscar_ficha(self, convocatoria_id):
        return con_descuentos(ALUMNI, GRUPO)


def test_soy_docente_de_la_ucb_no_pregunta_por_el_plantel():
    s = replace(servicios(), oferta=CatalogoConDescuentos([CIBER]))
    (r,) = charlar(s, "Soy docente de la UCB, ¿hay descuento?")
    assert r.temas == ["descuentos"]
    (r,) = charlar(s, "soy docente de la UCB, ¿quiénes son los docentes?")
    assert r.temas == ["docentes"]


class ClasificadorQueVeDocentes:
    """Como los embeddings reales: «soy docente de la UCB» se parece al tema docentes."""

    def puntuar(self, texto):
        return {"docentes": 0.9}


def test_un_fragmento_que_solo_dice_el_perfil_no_pasa_a_los_embeddings():
    temas = detectar_temas(ClasificadorQueVeDocentes(),
                           "Soy docente de la UCB, ¿hay descuento en el diplomado?", umbral=0.5)
    assert temas == ["descuentos"]


def test_en_el_chat_el_perfil_mencionado_filtra_los_descuentos():
    s = replace(servicios(), oferta=CatalogoConDescuentos([CIBER]))
    (r,) = charlar(s, "soy egresado de la UCB, ¿hay descuentos?")
    assert r.temas == ["descuentos"]
    assert "Con el perfil «Alumni UCB»" in r.respuesta
    assert "corporativo" not in r.respuesta


def test_pronto_pago_sin_la_palabra_descuento_es_del_descuento():
    (r,) = charlar(servicios(), "¿y por pronto pago?")
    assert r.temas == ["descuentos"]
    assert r.respuesta.startswith(f"Este es el descuento por pago al contado:\n{CONTADO}")
