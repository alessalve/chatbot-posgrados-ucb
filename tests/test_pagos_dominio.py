"""Reglas de planes de pago, cuentas y descuentos (Python puro, sin base de datos)."""

from decimal import Decimal

import pytest

from app.dominio.errores import ReglaIncumplida
from app.dominio.pagos import CuentaBancaria, Descuento, PlanDePago, importe, porcentaje

D = Decimal


@pytest.mark.parametrize(("escrito", "leido"), [
    ("4300", D("4300.00")), ("4300.50", D("4300.50")), ("4.300,50", D("4300.50")), ("4.300", D("4300.00")),
    ("4300,5", D("4300.50")), ("1.000.000", D("1000000.00")), (" 0 ", D("0.00")), ("", None),
])
def test_los_importes_se_leen_como_se_escriben_en_bolivia(escrito, leido):
    assert importe(escrito, "Monto") == leido


@pytest.mark.parametrize(("escrito", "mensaje"), [
    ("cuatro mil", "debe ser un importe"), ("-10", "positivo"), ("10,555", "dos decimales"),
    ("NaN", "positivo"), ("1e20", "positivo"),
])
def test_un_importe_mal_escrito_se_explica(escrito, mensaje):
    with pytest.raises(ReglaIncumplida, match=mensaje):
        importe(escrito, "Monto")


def test_el_plan_real_de_la_v5_cuadra():
    plan = PlanDePago(D("4300"), " Regular ", "BOB", D("1000"), 4, D("825"), True).validado()
    assert plan.nombre == "Regular" and plan.en_cuotas


def test_un_plan_que_no_cuadra_dice_cuanto_suma():
    with pytest.raises(ReglaIncumplida) as error:
        PlanDePago(D("4300"), "Regular", "BOB", D("1000"), 4, D("800")).validado()
    assert error.value.mensaje == ("El total no cuadra: el pago inicial (Bs 1.000,00) más 4 cuotas de Bs 800,00 "
                                   "suman Bs 4.200,00, pero el total escrito es Bs 4.300,00.")


def test_solo_el_total_es_un_plan_valido_sin_cuotas():
    plan = PlanDePago(D("4300"), "", "USD").validado()
    assert (plan.nombre, plan.en_cuotas, plan.pago_inicial) == ("Regular", False, None)


@pytest.mark.parametrize(("plan", "mensaje"), [
    (PlanDePago(None), "monto total"),
    (PlanDePago(D("0")), "monto total"),
    (PlanDePago(D("100"), moneda="EUR"), "moneda"),
    (PlanDePago(D("100"), pago_inicial=D("10"), cantidad_cuotas=3), "pago inicial \\(puede ser 0\\)"),
    (PlanDePago(D("100"), pago_inicial=D("0"), cantidad_cuotas=0, monto_cuota=D("0")), "entre 1 y 60"),
    (PlanDePago(D("100"), pago_inicial=D("100"), cantidad_cuotas=1, monto_cuota=D("0")), "mayor que cero"),
    (PlanDePago(D("100"), pago_inicial=D("0"), cantidad_cuotas=4, monto_cuota=D("25"), requiere_pago_inicial=True),
     "exigir el pago inicial"),
    (PlanDePago(D("100"), requiere_pago_inicial=True), "Solo un plan en cuotas"),
])
def test_planes_incompletos_o_incoherentes_se_explican(plan, mensaje):
    with pytest.raises(ReglaIncumplida, match=mensaje):
        plan.validado()


def test_sin_pago_inicial_las_cuotas_suman_el_total():
    assert PlanDePago(D("100"), pago_inicial=D("0"), cantidad_cuotas=4, monto_cuota=D("25")).validado().en_cuotas


def test_la_cuenta_limpia_guiones_y_exige_sus_datos():
    cuenta = CuentaBancaria(" Banco BISA ", "Corriente", "100-000-0099", "Universidad", " 1020 3040 ").validada()
    assert (cuenta.banco, cuenta.numero_cuenta, cuenta.nit) == ("Banco BISA", "1000000099", "10203040")
    with pytest.raises(ReglaIncumplida, match="solo lleva números"):
        CuentaBancaria("Banco", "Corriente", "ABC-1", "Universidad").validada()
    with pytest.raises(ReglaIncumplida, match="tipo de cuenta"):
        CuentaBancaria("Banco", "Plazo fijo", "1", "Universidad").validada()
    with pytest.raises(ReglaIncumplida, match="número de cuenta"):
        CuentaBancaria("Banco", "Corriente", " ", "Universidad").validada()


@pytest.mark.parametrize(("escrito", "leido"), [("10", D("10")), ("12,5", D("12.5")), ("12.50 %", D("12.50"))])
def test_el_porcentaje_se_lee_con_coma_o_punto(escrito, leido):
    assert porcentaje(escrito) == leido


@pytest.mark.parametrize("escrito", ["0", "100,01", "-5", "diez", "12,555", "1e30"])
def test_un_porcentaje_fuera_de_rango_se_explica(escrito):
    with pytest.raises(ReglaIncumplida, match="porcentaje"):
        Descuento("X", porcentaje(escrito)).validado()


def test_el_descuento_necesita_nombre():
    with pytest.raises(ReglaIncumplida, match="nombre del descuento"):
        Descuento(" ", D("10")).validado()
