"""Pruebas del registro de migraciones (scripts/migrar.py)."""

import dataclasses

import pytest

from scripts.migrar import ErrorMigracion, conectar, huella, leer_secuencia, linea_base, migrar

SILENCIO = lambda _: None  # noqa: E731


def test_la_huella_no_depende_del_salto_de_linea():
    assert huella("SELECT 1;\r\nSELECT 2;\r\n") == huella("SELECT 1;\nSELECT 2;\n")


def test_una_base_vacia_recibe_toda_la_secuencia_y_luego_nada(crear_base):
    config, crear = crear_base
    pasos = leer_secuencia()
    with conectar(config, crear()) as conexion:
        assert migrar(conexion, pasos, SILENCIO) == [p.archivo for p in pasos]
        assert migrar(conexion, pasos, SILENCIO) == []  # segunda vez: nada pendiente
        filas = conexion.execute("SELECT count(*) FROM mantenimiento.migraciones_aplicadas WHERE ejecutada").fetchone()[0]
        assert filas == len(pasos)


def test_un_archivo_aplicado_que_cambia_detiene_todo(crear_base):
    config, crear = crear_base
    pasos = leer_secuencia()
    with conectar(config, crear()) as conexion:
        migrar(conexion, pasos[:2], SILENCIO)
        modificado = [dataclasses.replace(pasos[0], sha256=huella(pasos[0].contenido + "-- cambio"))] + pasos[1:]
        with pytest.raises(ErrorMigracion, match="cambiaron"):
            migrar(conexion, modificado, SILENCIO)


def test_una_migracion_que_falla_no_queda_registrada(crear_base):
    config, crear = crear_base
    pasos = leer_secuencia()
    roto = dataclasses.replace(pasos[1], contenido="CREATE TABLE fallida (x int); SELECT 1/0;")
    with conectar(config, crear()) as conexion:
        with pytest.raises(ErrorMigracion, match="Falló"):
            migrar(conexion, [pasos[0], roto], SILENCIO)
        registradas = {f[0] for f in conexion.execute("SELECT archivo FROM mantenimiento.migraciones_aplicadas")}
        assert registradas == {pasos[0].archivo}
        # Tampoco quedó la tabla creada antes del error: todo el archivo se revirtió.
        assert conexion.execute("SELECT to_regclass('fallida')").fetchone()[0] is None


def test_la_linea_base_registra_sin_ejecutar(crear_base):
    config, crear = crear_base
    pasos = leer_secuencia()
    with conectar(config, crear()) as conexion:
        linea_base(conexion, pasos, pasos[2].archivo, SILENCIO)
        ejecutadas = conexion.execute("SELECT count(*) FROM mantenimiento.migraciones_aplicadas WHERE ejecutada").fetchone()[0]
        assert ejecutadas == 0
        assert conexion.execute("SELECT to_regclass('programas')").fetchone()[0] is None
        with pytest.raises(ErrorMigracion, match="una vez"):
            linea_base(conexion, pasos, pasos[2].archivo, SILENCIO)


def test_el_registro_vive_en_mantenimiento(crear_base):
    config, crear = crear_base
    pasos = leer_secuencia()
    with conectar(config, crear()) as conexion:
        migrar(conexion, pasos[:1], SILENCIO)
        assert conexion.execute("SELECT to_regclass('public.migraciones_aplicadas')").fetchone()[0] is None
        assert conexion.execute(
            "SELECT count(*) FROM mantenimiento.migraciones_aplicadas"
        ).fetchone()[0] == 1


def test_un_registro_antiguo_en_public_se_mueve_con_sus_filas(crear_base):
    """Bases creadas antes del 10/12/2026: el registro estaba en public."""
    config, crear = crear_base
    pasos = leer_secuencia()
    with conectar(config, crear()) as conexion:
        migrar(conexion, pasos[:2], SILENCIO)
        conexion.execute("ALTER TABLE mantenimiento.migraciones_aplicadas SET SCHEMA public")
        conexion.commit()
        assert migrar(conexion, pasos[:2], SILENCIO) == []  # no vuelve a ejecutar nada
        assert conexion.execute("SELECT to_regclass('public.migraciones_aplicadas')").fetchone()[0] is None
