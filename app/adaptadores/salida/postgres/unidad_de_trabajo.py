"""Unidad de trabajo sobre psycopg: una conexión y una transacción por operación del panel.

Los repositorios de escritura (etapas 2 a 8) recibirán `unidad.conexion`, así todos
escriben en la misma transacción. Si algo falla, se revierte todo.
"""

import logging
from contextlib import AbstractContextManager
from types import TracebackType
from typing import Self

import psycopg

from app.adaptadores.salida.postgres.conexion import Conectar
from app.dominio.errores import ReglaIncumplida

registro = logging.getLogger(__name__)

MENSAJE_RESTRICCION = (
    "Los datos no cumplen una regla de la base de datos, así que no se guardó nada. "
    "Revisa los valores e inténtalo de nuevo."
)


class UnidadDeTrabajoPostgres:
    def __init__(self, conectar: Conectar):
        self._conectar = conectar
        self._contexto: AbstractContextManager[psycopg.Connection] | None = None
        self._conexion: psycopg.Connection | None = None

    @property
    def conexion(self) -> psycopg.Connection:
        if self._conexion is None:
            raise RuntimeError("La unidad de trabajo se usa dentro de un bloque `with`.")
        return self._conexion

    def __enter__(self) -> Self:
        self._contexto = self._conectar()
        self._conexion = self._contexto.__enter__()
        return self

    def confirmar(self) -> None:
        self.conexion.commit()

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        error: BaseException | None,
        traza: TracebackType | None,
    ) -> None:
        contexto, conexion = self._contexto, self.conexion
        self._contexto = self._conexion = None
        try:
            # Revierte lo que no se confirmó: por un error o porque el caso de uso no
            # llamó a confirmar(). Después de confirmar(), no queda nada que revertir.
            conexion.rollback()
        finally:
            contexto.__exit__(None, None, None)
        if isinstance(error, psycopg.errors.IntegrityError):
            # La base es la última barrera: si una restricción (CHECK, FK, UNIQUE o un
            # disparador) rechaza el cambio, la persona recibe un mensaje claro. El
            # registro guarda solo el nombre de la restricción: el texto de psycopg puede
            # incluir valores, como un teléfono, y no se escriben datos personales.
            registro.warning(
                "La base rechazó un cambio del panel: %s (%s)",
                error.diag.constraint_name or "disparador", error.sqlstate,
            )
            raise ReglaIncumplida(MENSAJE_RESTRICCION) from error
