"""Casos de uso del plan de pago, los medios de pago y los descuentos, con dobles en memoria."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.dominio.convocatorias import DatosConvocatoria
from app.dominio.errores import NoEncontrado, PermisoDenegado, ReglaIncumplida
from app.dominio.pagos import CuentaBancaria, Descuento, PlanDePago
from tests.dobles_panel import crear_panel

D = Decimal
CLAVE = "caballo correcto batería grapa"
COMPLETA = DatosConvocatoria(
    5, "Cochabamba", modalidad="virtual", fecha_inicio=date(2026, 12, 7), fecha_fin=date(2027, 3, 22),
    horario="Lunes y miércoles de 19:00 a 22:00", objetivo="Formar profesionales.")
NUEVO = PlanDePago(D("5000"), "Al crédito", "BOB", D("1000"), 5, D("800"), True)


def actor(panel, correo):
    return panel.acceso.usuario_de_la_sesion(panel.acceso.ingresar(correo, CLAVE, "10.0.0.1").token)


@pytest.fixture
def panel():
    p = crear_panel()
    b = p.base
    p.coord_id = b.agregar_usuario("Coord", "coord@ucb.edu.bo", "coordinador", contrasena=CLAVE)
    p.ana_id = b.agregar_usuario("Ana", "ana@ucb.edu.bo", "responsable_academico", contrasena=CLAVE)
    b.agregar_usuario("Admin", "admin@ucb.edu.bo", "administrador", contrasena=CLAVE)
    b.estado.departamentos[1]["coordinador"] = p.coord_id
    b.estado.carreras[1]["responsable"] = p.ana_id
    p.v5 = p.agregar_convocatoria(10, 5, datos=COMPLETA, estado="inscripciones_abiertas", plan=True, modulos=3)
    p.borrador = p.agregar_convocatoria(10, 6, datos=replace(COMPLETA, numero_version=6), plan=True)
    p.ajena = p.agregar_convocatoria(20, 4, datos=replace(COMPLETA, numero_version=4))
    p.cuenta = p.agregar_cuenta()
    p.contado = p.agregar_descuento("Pago al contado", "8")
    p.coord, p.ana, p.admin = (actor(p, c) for c in ("coord@ucb.edu.bo", "ana@ucb.edu.bo", "admin@ucb.edu.bo"))
    return p


# --- Plan de pago -----------------------------------------------------------------------------------------


def test_guardar_reemplaza_el_plan_de_la_convocatoria(panel):
    panel.planes.guardar(panel.ana, panel.v5, NUEVO)
    convocatoria, plan = panel.planes.plan(panel.ana, panel.v5)
    assert plan == NUEVO and convocatoria.tiene_plan_de_pago


def test_un_plan_que_no_cuadra_no_se_guarda(panel):
    antes = panel.base.estado.planes[panel.v5]
    with pytest.raises(ReglaIncumplida, match="no cuadra"):
        panel.planes.guardar(panel.ana, panel.v5, replace(NUEVO, monto_cuota=D("700")))
    assert panel.base.estado.planes[panel.v5] == antes


def test_con_inscripciones_abiertas_el_plan_no_se_elimina(panel):
    with pytest.raises(ReglaIncumplida, match="necesita su plan de pago"):
        panel.planes.eliminar(panel.ana, panel.v5)
    assert panel.v5 in panel.base.estado.planes


def test_en_borrador_el_plan_si_se_elimina(panel):
    panel.planes.eliminar(panel.ana, panel.borrador)
    assert panel.planes.plan(panel.ana, panel.borrador)[1] is None


def test_el_plan_de_otra_carrera_no_existe_para_la_responsable(panel):
    for operacion in (lambda: panel.planes.plan(panel.ana, panel.ajena),
                      lambda: panel.planes.guardar(panel.ana, panel.ajena, NUEVO),
                      lambda: panel.planes.eliminar(panel.ana, panel.ajena)):
        with pytest.raises(NoEncontrado):
            operacion()
    assert panel.ajena not in panel.base.estado.planes
    panel.planes.guardar(panel.coord, panel.ajena, NUEVO)  # el coordinador sí: es de su departamento


def test_el_administrador_no_toca_planes(panel):
    with pytest.raises(PermisoDenegado):
        panel.planes.plan(panel.admin, panel.v5)


# --- Medios de pago -----------------------------------------------------------------------------------------


def test_el_coordinador_registra_edita_deshabilita_y_elimina_una_cuenta(panel):
    nueva = panel.medios_pago.registrar(panel.coord, CuentaBancaria("Banco Unión", "Caja de ahorro", "1-0099",
                                                                    "Universidad de Prueba"))
    assert panel.medios_pago.cuenta(panel.coord, nueva).cuenta.numero_cuenta == "10099"
    panel.medios_pago.editar(panel.coord, nueva, CuentaBancaria("Banco Unión", "Corriente", "10099", "Universidad"))
    panel.medios_pago.habilitar(panel.coord, nueva, False)
    medio = panel.medios_pago.cuenta(panel.coord, nueva)
    assert (medio.cuenta.tipo_cuenta, medio.habilitado) == ("Corriente", False)
    panel.medios_pago.eliminar(panel.coord, nueva)
    assert [m.id for m in panel.medios_pago.listar(panel.coord)] == [panel.cuenta]


def test_los_medios_de_pago_son_solo_del_coordinador(panel):
    for operacion in (lambda: panel.medios_pago.listar(panel.ana),
                      lambda: panel.medios_pago.registrar(panel.ana, CuentaBancaria("B", "Corriente", "1", "T")),
                      lambda: panel.medios_pago.habilitar(panel.ana, panel.cuenta, False),
                      lambda: panel.medios_pago.eliminar(panel.admin, panel.cuenta)):
        with pytest.raises(PermisoDenegado):
            operacion()
    assert panel.base.estado.medios[panel.cuenta]["habilitado"]


def test_un_qr_no_se_edita_como_cuenta(panel):
    panel.base.estado.medios[99] = {"tipo": "qr", "cuenta": None, "habilitado": True}
    # Desde la etapa 6 el QR tiene sus propias operaciones (ServiciosQrPago); antes el
    # mensaje remitía a «la sección de archivos», que todavía no existía.
    with pytest.raises(ReglaIncumplida, match="es un QR: se reemplaza o se elimina"):
        panel.medios_pago.editar(panel.coord, 99, CuentaBancaria("B", "Corriente", "1", "T"))
    with pytest.raises(NoEncontrado):
        panel.medios_pago.cuenta(panel.coord, 12345)


# --- Descuentos ----------------------------------------------------------------------------------------------


def test_registrar_editar_y_eliminar_un_descuento(panel):
    nuevo = panel.descuentos.registrar(panel.coord, Descuento("Descuento exalumno", D("20"), 2, "Acumulable."))
    guardado, _ = panel.descuentos.descuento(panel.coord, nuevo)
    assert (guardado.perfil, guardado.datos.porcentaje) == ("Alumni UCB", D("20"))
    panel.descuentos.editar(panel.coord, nuevo, Descuento("Descuento exalumno", D("25"), 2))
    assert panel.base.estado.descuentos[nuevo].porcentaje == D("25")
    assert panel.descuentos.eliminar(panel.coord, nuevo) == "Descuento exalumno"


def test_no_hay_dos_descuentos_con_el_mismo_nombre(panel):
    with pytest.raises(ReglaIncumplida, match="Ya hay un descuento"):
        panel.descuentos.registrar(panel.coord, Descuento("PAGO AL CONTADO", D("5")))
    panel.descuentos.editar(panel.coord, panel.contado, Descuento("Pago al contado", D("10")))  # el mismo: sí


def test_un_perfil_desactivado_no_se_asigna_pero_se_conserva(panel):
    with pytest.raises(ReglaIncumplida, match="perfil activo"):
        panel.descuentos.registrar(panel.coord, Descuento("Externos", D("5"), 3))
    with pytest.raises(ReglaIncumplida, match="perfil activo"):
        panel.descuentos.registrar(panel.coord, Descuento("Inventado", D("5"), 77))
    viejo = panel.agregar_descuento("Externos", "5", perfil_id=3)
    panel.descuentos.editar(panel.coord, viejo, Descuento("Externos", D("6"), 3))  # ya lo tenía
    assert panel.descuentos.descuento(panel.coord, viejo)[0].perfil_activo is False


def test_los_descuentos_son_solo_del_coordinador(panel):
    with pytest.raises(PermisoDenegado):
        panel.descuentos.listar(panel.ana)
    with pytest.raises(PermisoDenegado):
        panel.descuentos.eliminar(panel.ana, panel.contado)
    assert panel.contado in panel.base.estado.descuentos
