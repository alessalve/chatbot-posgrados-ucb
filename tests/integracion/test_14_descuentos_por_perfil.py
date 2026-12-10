"""Migración 14 y carga 08: descuentos por perfil de la tabla del 07/12/2026."""

from decimal import Decimal

from app.adaptadores.salida.postgres.conexion import fabrica_conexiones
from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from app.aplicacion.consultas.ficha import describir_descuentos
from scripts.migrar import conectar, leer_secuencia, migrar


def test_existe_el_perfil_del_personal_ucb(bd):
    fila = bd.execute("SELECT nombre FROM perfiles_postulante WHERE codigo = 'personal_ucb'").fetchone()
    assert fila == ("Docente o administrativo UCB",)


def test_descuentos_de_la_tabla_para_todos_los_posgrados(bd):
    filas = bd.execute(
        """
        SELECT p.codigo, d.porcentaje, d.descripcion
        FROM descuentos d
        JOIN perfiles_postulante p ON p.id = d.perfil_id
        ORDER BY p.codigo
        """
    ).fetchall()
    # Migración 24: el grupo mínimo y si se suma al contado quedaron escritos en la descripción.
    suma = "Se puede sumar al descuento del pago al contado."
    assert filas == [
        ("alumni", Decimal("20.00"), suma),
        ("corporativo", Decimal("10.00"),
         "Para grupos de al menos 5 personas. Las personas deben ser de la misma empresa. "
         f"Si son más de 5, el porcentaje puede ser mayor. {suma}"),
        ("personal_ucb", Decimal("20.00"), suma),
    ]


def test_el_pago_al_contado_no_dice_que_se_suma_consigo_mismo(bd):
    assert bd.execute("SELECT descripcion FROM descuentos WHERE perfil_id IS NULL").fetchone() == (
        "El pago debe ser realizado antes del primer día de clases.",)


def test_la_ficha_lista_los_tres_descuentos_y_el_chat_suma_el_contado(crear_base):
    config, crear = crear_base
    nombre = crear()
    with conectar(config, nombre) as conexion:
        migrar(conexion, leer_secuencia(), salida=lambda _: None)
        convocatoria = conexion.execute("SELECT id FROM convocatorias LIMIT 1").fetchone()[0]

    conectar_app = fabrica_conexiones(config.postgres_host, config.postgres_puerto, nombre,
                                      config.postgres_usuario, config.postgres_contrasena)
    ficha = OfertaPostgres(conectar_app).buscar_ficha(convocatoria)
    assert {d.perfil for d in ficha.descuentos if not d.para_todos} == {"alumni", "corporativo", "personal_ucb"}

    texto = describir_descuentos(ficha, "personal_ucb").texto
    assert "Pago al contado: 8 % de descuento" in texto
    assert "Descuento docente/administrativo UCB: 20 %" in texto
    assert "exalumno" not in texto
