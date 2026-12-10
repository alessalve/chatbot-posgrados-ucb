"""Descuentos en PostgreSQL.

Desde la migración 24 un descuento es nombre, porcentaje, una descripción literal y,
opcionalmente, el perfil al que corresponde. Vale para todos los programas; sin perfil
vale para todos (el del pago al contado).
"""

from decimal import Decimal

import pytest

from app.adaptadores.salida.postgres.conexion import fabrica_conexiones
from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from scripts.migrar import conectar, leer_secuencia, migrar
from tests.integracion.conftest import rechaza

INSERTAR = ("INSERT INTO descuentos (nombre, perfil_id, porcentaje, descripcion) "
            "VALUES (%s, (SELECT id FROM perfiles_postulante WHERE codigo = %s), %s, %s)")


@pytest.mark.parametrize(
    ("porcentaje", "rechazado"),
    [(10, False), (12.5, False), (100, False), (0, True), (101, True), ("NaN", True)],
)
def test_el_porcentaje_va_de_0_a_100(bd, porcentaje, rechazado):
    assert rechaza(bd, INSERTAR, ("Prueba", "alumni", porcentaje, None)) == rechazado


def test_el_nombre_no_se_repite_ni_queda_vacio(bd):
    assert rechaza(bd, INSERTAR, ("Descuento exalumno", "alumni", 15, None))  # ya existe (carga 08)
    assert rechaza(bd, INSERTAR, ("   ", "alumni", 15, None))


def test_ya_no_hay_columnas_que_solo_armaban_el_texto(bd):
    columnas = {f[0] for f in bd.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'descuentos'")}
    assert columnas == {"id", "nombre", "porcentaje", "descripcion", "perfil_id"}


def test_la_ficha_trae_el_contado_primero_y_luego_por_perfil(crear_base):
    config, crear = crear_base
    nombre = crear()
    with conectar(config, nombre) as conexion:
        migrar(conexion, leer_secuencia(), salida=lambda _: None)
        convocatoria = conexion.execute("SELECT id FROM convocatorias LIMIT 1").fetchone()[0]
        conexion.execute("DELETE FROM descuentos WHERE perfil_id IS NOT NULL")
        conexion.execute(INSERTAR, ("Descuento corporativo", "corporativo", 15, "Para grupos de al menos 3 personas."))
        conexion.execute(INSERTAR, ("Descuento alumni", "alumni", 10, None))
        conexion.commit()

    conectar_app = fabrica_conexiones(config.postgres_host, config.postgres_puerto, nombre,
                                      config.postgres_usuario, config.postgres_contrasena)
    ficha = OfertaPostgres(conectar_app).buscar_ficha(convocatoria)
    assert [(d.nombre, d.perfil, d.porcentaje) for d in ficha.descuentos] == [
        ("Pago al contado", None, Decimal("8.00")),  # sin perfil: vale para todos y va primero
        ("Descuento alumni", "alumni", Decimal("10.00")),  # luego, en el orden de los perfiles
        ("Descuento corporativo", "corporativo", Decimal("15.00")),
    ]
