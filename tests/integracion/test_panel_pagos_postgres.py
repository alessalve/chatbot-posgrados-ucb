"""Plan de pago, cuentas bancarias y descuentos contra PostgreSQL real, con los
privilegios de la aplicación.

Base propia migrada desde cero (con los datos reales de la V5). Comprueba lo que las
pruebas en memoria no pueden: que la base rechaza un plan que no cuadra aunque se
salte el dominio, y que el chat publica el plan, la cuenta y el descuento nuevos.
"""

from contextlib import contextmanager
from dataclasses import replace
from decimal import Decimal

import pytest

from app.adaptadores.salida.postgres.acceso import UnidadDeTrabajoAccesoPostgres
from app.adaptadores.salida.postgres.convocatorias import UnidadDeTrabajoConvocatoriasPostgres
from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from app.adaptadores.salida.postgres.pagos import UnidadDeTrabajoPagosPostgres
from app.aplicacion.panel.convocatorias import ServiciosConvocatorias
from app.aplicacion.panel.pagos import ServiciosDescuentos, ServiciosMediosPago, ServiciosPlanes
from app.dominio.errores import ReglaIncumplida
from app.dominio.pagos import CuentaBancaria, Descuento, PlanDePago
from scripts.migrar import conectar, leer_secuencia, migrar

D = Decimal
NUEVO = PlanDePago(D("5000"), "Al crédito", "BOB", D("1000"), 5, D("800"), True)


@pytest.fixture(scope="module")
def sistema(crear_base):
    config, crear = crear_base
    nombre = crear()
    with conectar(config, nombre) as conexion:
        migrar(conexion, leer_secuencia(), salida=lambda _: None)

    @contextmanager
    def como_aplicacion():
        with conectar(config, nombre) as conexion:
            conexion.execute("SET ROLE chatbot_aplicacion")
            conexion.commit()
            yield conexion

    class Sistema:
        def consulta(self, sql, parametros=()):
            with como_aplicacion() as conexion:
                return conexion.execute(sql, parametros).fetchall()

        def coordinador(self):
            with UnidadDeTrabajoAccesoPostgres(como_aplicacion) as unidad:
                return unidad.cuentas.cargar_usuario(self.coordinador_id)

        def ficha(self):
            return self.oferta.buscar_ficha(self.v5)

    s = Sistema()
    nueva_unidad = lambda: UnidadDeTrabajoPagosPostgres(como_aplicacion)  # noqa: E731
    s.planes, s.medios, s.descuentos = (ServiciosPlanes(nueva_unidad), ServiciosMediosPago(nueva_unidad),
                                        ServiciosDescuentos(nueva_unidad))
    s.convocatorias = ServiciosConvocatorias(lambda: UnidadDeTrabajoConvocatoriasPostgres(como_aplicacion))
    s.oferta, s.como_aplicacion = OfertaPostgres(como_aplicacion), como_aplicacion
    [(s.coordinador_id,)] = s.consulta("SELECT coordinador_id FROM departamentos ORDER BY id LIMIT 1")
    [(s.v5,)] = s.consulta(
        "SELECT c.id FROM convocatorias c JOIN programas p ON p.id = c.programa_id "
        "WHERE p.nombre LIKE %s AND c.numero_version = 5", ("Diplomado en Ciberseguridad%",))
    return s


def test_el_chat_publica_el_plan_nuevo(sistema):
    sistema.planes.guardar(sistema.coordinador(), sistema.v5, NUEVO)
    [plan] = sistema.ficha().planes
    assert (plan.nombre, plan.monto_total, plan.pago_inicial, plan.cantidad_cuotas, plan.monto_cuota) == (
        "Al crédito", D("5000"), D("1000"), 5, D("800"))
    # Guardar otra vez reemplaza (una convocatoria tiene un plan): no se duplica.
    sistema.planes.guardar(sistema.coordinador(), sistema.v5, replace(NUEVO, nombre="Regular"))
    assert [p.nombre for p in sistema.ficha().planes] == ["Regular"]


def test_la_base_rechaza_un_plan_que_no_cuadra_aunque_se_salte_el_dominio(sistema):
    with pytest.raises(ReglaIncumplida), UnidadDeTrabajoPagosPostgres(sistema.como_aplicacion) as unidad:
        unidad.planes.guardar(sistema.v5, replace(NUEVO, monto_cuota=D("700")))  # sin validado()
        unidad.confirmar()
    assert sistema.ficha().planes[0].monto_cuota == D("800")


def test_el_plan_de_un_borrador_se_elimina_y_el_de_una_abierta_no(sistema):
    coordinador = sistema.coordinador()
    v6, _ = sistema.convocatorias.duplicar(coordinador, sistema.v5)
    assert sistema.planes.plan(coordinador, v6)[1].nombre == "Regular"  # la copia trae el plan
    sistema.planes.eliminar(coordinador, v6)
    assert sistema.consulta("SELECT count(*) FROM planes_pago WHERE convocatoria_id = %s", (v6,)) == [(0,)]
    with pytest.raises(ReglaIncumplida, match="necesita su plan"):
        sistema.planes.eliminar(coordinador, sistema.v5)


def test_el_chat_ofrece_la_cuenta_nueva_y_deja_de_ofrecerla_al_deshabilitarla(sistema):
    coordinador = sistema.coordinador()
    nueva = sistema.medios.registrar(coordinador, CuentaBancaria("Banco de Prueba", "Caja de ahorro", "1000-0099",
                                                                 "Universidad de Prueba"))
    assert "10000099" in [c.numero_cuenta for c in sistema.ficha().cuentas]
    sistema.medios.habilitar(coordinador, nueva, False)
    assert "10000099" not in [c.numero_cuenta for c in sistema.ficha().cuentas]
    sistema.medios.eliminar(coordinador, nueva)
    assert sistema.consulta("SELECT count(*) FROM medios_pago WHERE id = %s", (nueva,)) == [(0,)]


def test_el_chat_informa_el_descuento_nuevo(sistema):
    coordinador = sistema.coordinador()
    _, perfiles = sistema.descuentos.listar(coordinador)
    externo = next(p for p in perfiles if p.nombre == "Profesional externo")
    nuevo = sistema.descuentos.registrar(coordinador, Descuento("Descuento de prueba", D("12.5"), externo.id,
                                                                "Válido hasta el inicio de clases."))
    informado = {d.nombre: d for d in sistema.ficha().descuentos}["Descuento de prueba"]
    assert (informado.porcentaje, informado.perfil_nombre) == (D("12.50"), "Profesional externo")
    with pytest.raises(ReglaIncumplida, match="Ya hay un descuento"):
        sistema.descuentos.registrar(coordinador, Descuento("descuento de prueba", D("5")))
    sistema.descuentos.eliminar(coordinador, nuevo)
    assert "Descuento de prueba" not in [d.nombre for d in sistema.ficha().descuentos]
