"""Restricciones de la migración 07 y lectura de descuentos desde PostgreSQL."""

import pytest

from app.adaptadores.salida.postgres.conexion import fabrica_conexiones
from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from scripts.migrar import conectar, leer_secuencia, migrar
from tests.integracion.conftest import rechaza

INSERTAR = ("INSERT INTO descuentos (tipo_descuento, perfil, porcentaje, es_grupal, minimo_personas, "
            "convocatoria_id, tipo_programa) VALUES (%s, %s, %s, %s, %s, %s, %s)")


@pytest.mark.parametrize(
    ("porcentaje", "es_grupal", "minimo", "rechazado"),
    [
        (10, False, None, False),
        (0, False, None, True),  # el porcentaje debe ser mayor que 0
        (101, False, None, True),  # y como máximo 100
        (15, True, 3, False),
        (15, True, None, True),  # grupal sin mínimo de personas
        (15, False, 3, True),  # mínimo de personas sin ser grupal
        (15, True, 1, True),  # un grupo tiene al menos 2 personas
    ],
)
def test_porcentaje_y_condicion_grupal(bd, porcentaje, es_grupal, minimo, rechazado):
    assert rechaza(bd, INSERTAR, ("Prueba", "alumni", porcentaje, es_grupal, minimo, None, None)) == rechazado


def test_un_solo_alcance(bd):
    convocatoria = bd.execute("SELECT id FROM convocatorias LIMIT 1").fetchone()[0]
    assert rechaza(bd, INSERTAR, ("Prueba", "alumni", 10, False, None, convocatoria, "diplomado"))


def test_un_descuento_vigente_por_tipo_perfil_y_alcance(bd):
    bd.execute(INSERTAR, ("Descuento alumni", "alumni", 10, False, None, None, None))
    assert rechaza(bd, INSERTAR, ("Descuento alumni", "alumni", 15, False, None, None, None))


def test_la_ficha_trae_el_descuento_mas_especifico(crear_base):
    config, crear = crear_base
    nombre = crear()
    with conectar(config, nombre) as conexion:
        migrar(conexion, leer_secuencia(), salida=lambda _: None)
        convocatoria = conexion.execute("SELECT id FROM convocatorias LIMIT 1").fetchone()[0]
        # Sin los descuentos de la carga 08, para ver solo la regla de especificidad.
        conexion.execute("DELETE FROM descuentos WHERE NOT por_pago_al_contado")
        conexion.execute(INSERTAR, ("Descuento alumni", "alumni", 10, False, None, None, None))  # general
        conexion.execute(INSERTAR, ("Descuento alumni", "alumni", 20, False, None, convocatoria, None))  # propio
        conexion.execute(INSERTAR, ("Descuento corporativo", "corporativo", 15, True, 3, None, "diplomado"))
        conexion.execute(INSERTAR, ("Descuento maestría", "externo", 5, False, None, None, "maestria"))  # otro tipo
        conexion.commit()

    conectar_app = fabrica_conexiones(config.postgres_host, config.postgres_puerto, nombre,
                                      config.postgres_usuario, config.postgres_contrasena)
    ficha = OfertaPostgres(conectar_app).buscar_ficha(convocatoria)
    assert [(d.tipo, str(d.porcentaje)) for d in ficha.descuentos] == [
        ("Pago al contado", "8.00"),  # el del pago al contado va primero (migración 20)
        ("Descuento alumni", "20.00"),  # gana el de la convocatoria sobre el general
        ("Descuento corporativo", "15.00"),
    ]
