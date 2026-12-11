"""La unidad de trabajo guarda todo junto o no guarda nada (PostgreSQL real).

Usa una base temporal propia, vacía y sin migraciones, con una tabla de prueba:
aquí sí se confirman transacciones, y no deben afectar a la base que comparten
las demás pruebas de integración.
"""

import psycopg
import pytest

from app.adaptadores.salida.postgres.conexion import fabrica_conexiones
from app.adaptadores.salida.postgres.unidad_de_trabajo import UnidadDeTrabajoPostgres
from app.dominio.errores import ReglaIncumplida
from scripts.migrar import conectar


@pytest.fixture(scope="module")
def conectar_prueba(crear_base):
    config, crear = crear_base
    nombre = crear()
    with conectar(config, nombre) as conexion:
        conexion.execute(
            "CREATE TABLE notas (id int PRIMARY KEY, texto text NOT NULL CHECK (texto <> ''))"
        )
    return fabrica_conexiones(
        config.postgres_host, config.postgres_puerto, nombre,
        config.postgres_usuario, config.postgres_contrasena,
    )


@pytest.fixture
def unidad(conectar_prueba):
    with conectar_prueba() as conexion:
        conexion.execute("TRUNCATE notas")
    return UnidadDeTrabajoPostgres(conectar_prueba)


def notas(conectar_prueba) -> list[tuple]:
    with conectar_prueba() as conexion:
        return conexion.execute("SELECT id, texto FROM notas ORDER BY id").fetchall()


def test_confirmar_guarda_todos_los_cambios(unidad, conectar_prueba):
    with unidad:
        unidad.conexion.execute("INSERT INTO notas VALUES (1, 'plan'), (2, 'módulo')")
        unidad.confirmar()
    assert notas(conectar_prueba) == [(1, "plan"), (2, "módulo")]


def test_sin_confirmar_no_se_guarda_nada(unidad, conectar_prueba):
    with unidad:
        unidad.conexion.execute("INSERT INTO notas VALUES (1, 'plan')")
    assert notas(conectar_prueba) == []


def test_un_error_a_mitad_de_camino_revierte_lo_anterior(unidad, conectar_prueba):
    with pytest.raises(ValueError), unidad:
        unidad.conexion.execute("INSERT INTO notas VALUES (1, 'plan')")
        raise ValueError("falla la validación del segundo paso")
    assert notas(conectar_prueba) == []


def test_una_restriccion_de_la_base_llega_como_regla_incumplida(unidad, conectar_prueba):
    with pytest.raises(ReglaIncumplida) as error, unidad:
        unidad.conexion.execute("INSERT INTO notas VALUES (1, 'plan')")
        unidad.conexion.execute("INSERT INTO notas VALUES (2, '')")  # viola el CHECK
        unidad.confirmar()
    assert "no se guardó nada" in error.value.mensaje
    assert isinstance(error.value.__cause__, psycopg.errors.CheckViolation)
    assert notas(conectar_prueba) == []


def test_cada_uso_es_una_transaccion_nueva(unidad, conectar_prueba):
    with unidad:
        unidad.conexion.execute("INSERT INTO notas VALUES (1, 'primera')")
        unidad.confirmar()
    with unidad:
        unidad.conexion.execute("INSERT INTO notas VALUES (2, 'segunda')")
    assert notas(conectar_prueba) == [(1, "primera")]


def test_fuera_del_bloque_no_hay_conexion(unidad):
    with pytest.raises(RuntimeError):
        unidad.conexion
    with unidad:
        pass
    with pytest.raises(RuntimeError):
        unidad.confirmar()
