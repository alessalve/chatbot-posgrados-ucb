"""Migración 14 y carga 08: descuentos por perfil de la tabla del 07/12/2026."""

from decimal import Decimal

from app.adaptadores.salida.postgres.conexion import fabrica_conexiones
from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from app.aplicacion.consultas.ficha import describir_descuentos
from scripts.migrar import conectar, leer_secuencia, migrar
from tests.integracion.conftest import rechaza


def test_existe_el_perfil_del_personal_ucb(bd):
    fila = bd.execute("SELECT nombre FROM perfiles_postulante WHERE codigo = 'personal_ucb'").fetchone()
    assert fila == ("Docente o administrativo UCB",)


def test_descuentos_de_la_tabla_para_todos_los_posgrados(bd):
    filas = bd.execute(
        """
        SELECT perfil, porcentaje, es_grupal, minimo_personas, acumulable_con_contado
        FROM descuentos
        WHERE NOT por_pago_al_contado AND convocatoria_id IS NULL AND tipo_programa IS NULL
        ORDER BY perfil
        """
    ).fetchall()
    assert filas == [
        ("alumni", Decimal("20.00"), False, None, True),
        ("corporativo", Decimal("10.00"), True, 5, True),
        ("personal_ucb", Decimal("20.00"), False, None, True),
    ]


def test_la_regla_del_contado_no_se_suma_consigo_misma(bd):
    assert rechaza(bd, "UPDATE descuentos SET acumulable_con_contado = true WHERE por_pago_al_contado")


def test_la_ficha_lista_los_tres_descuentos_y_el_chat_suma_el_contado(crear_base):
    config, crear = crear_base
    nombre = crear()
    with conectar(config, nombre) as conexion:
        migrar(conexion, leer_secuencia(), salida=lambda _: None)
        convocatoria = conexion.execute("SELECT id FROM convocatorias LIMIT 1").fetchone()[0]

    conectar_app = fabrica_conexiones(config.postgres_host, config.postgres_puerto, nombre,
                                      config.postgres_usuario, config.postgres_contrasena)
    ficha = OfertaPostgres(conectar_app).buscar_ficha(convocatoria)
    assert {(d.perfil, d.acumulable_con_contado) for d in ficha.descuentos if not d.por_pago_al_contado} == {
        ("alumni", True), ("corporativo", True), ("personal_ucb", True),
    }

    texto = describir_descuentos(ficha, "personal_ucb").texto
    assert "Pago al contado: 8 % de descuento" in texto
    assert "Descuento docente/administrativo UCB: 20 %" in texto
    assert "exalumno" not in texto
