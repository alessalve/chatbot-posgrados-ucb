"""Bases temporales para probar las migraciones contra PostgreSQL real.

Cada base se crea vacía, recibe la secuencia completa con scripts/migrar.py y se
borra al terminar. Si PostgreSQL no está disponible, estas pruebas se omiten.
Nunca tocan la base de desarrollo.
"""

import uuid
from collections.abc import Iterator

import psycopg
import pytest
from psycopg import sql

from app.configuracion import cargar_configuracion
from scripts.migrar import conectar, leer_secuencia, migrar


def _administrar():
    config = cargar_configuracion()
    try:
        conexion = conectar(config, "postgres")
    except psycopg.OperationalError:
        pytest.skip("PostgreSQL no está disponible: se omiten las pruebas de integración.")
    conexion.autocommit = True
    return config, conexion


@pytest.fixture(scope="session")
def crear_base():
    """Fábrica de bases vacías; las borra todas al final de la sesión."""
    config, admin = _administrar()
    creadas = []

    def crear() -> str:
        nombre = f"prueba_{uuid.uuid4().hex[:12]}"
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(nombre)))
        creadas.append(nombre)
        return nombre

    yield config, crear
    for nombre in creadas:
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(nombre)))
    admin.close()


@pytest.fixture(scope="session")
def base_migrada(crear_base) -> str:
    """Una base con toda la secuencia aplicada, compartida por las pruebas de restricciones."""
    config, crear = crear_base
    nombre = crear()
    with conectar(config, nombre) as conexion:
        migrar(conexion, leer_secuencia(), salida=lambda _: None)
    return nombre


@pytest.fixture
def bd(crear_base, base_migrada) -> Iterator[psycopg.Connection]:
    """Conexión a la base migrada. Todo lo que haga la prueba se revierte al final."""
    config, _ = crear_base
    conexion = conectar(config, base_migrada)
    # Abre la transacción exterior desde el principio: así cada `transaction()` de la
    # prueba es un punto de guardado y nada llega a confirmarse en la base compartida.
    conexion.execute("SELECT 1")
    try:
        yield conexion
    finally:
        conexion.rollback()
        conexion.close()


def rechaza(bd: psycopg.Connection, consulta: str, parametros=()) -> bool:
    """True si la base rechaza la operación (por una restricción o un permiso)."""
    try:
        with bd.transaction():
            bd.execute(consulta, parametros)
    except psycopg.errors.IntegrityError:
        return True
    except psycopg.errors.InsufficientPrivilege:
        return True
    except psycopg.errors.CheckViolation:
        return True
    return False
