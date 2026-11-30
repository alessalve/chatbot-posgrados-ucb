from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager

import psycopg

from app.aplicacion.errores import BaseDeDatosNoDisponible

Conectar = Callable[[], AbstractContextManager[psycopg.Connection]]


def fabrica_conexiones(
    host: str, puerto: str, base: str, usuario: str, contrasena: str
) -> Conectar:
    """Devuelve una función que abre una conexión por uso, dentro de un `with`.

    Al salir del bloque se confirma la transacción (o se revierte si hubo error)
    y se cierra la conexión. Una caída de PostgreSQL se traduce aquí al error de
    la aplicación, así las capas internas no conocen psycopg.
    """

    @contextmanager
    def conectar() -> Iterator[psycopg.Connection]:
        try:
            with psycopg.connect(
                host=host,
                port=puerto,
                dbname=base,
                user=usuario,
                password=contrasena,
                connect_timeout=5,
            ) as conexion:
                yield conexion
        except psycopg.OperationalError as error:
            raise BaseDeDatosNoDisponible("La base de datos no está disponible.") from error

    return conectar
