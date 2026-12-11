"""Puertos de los casos de uso del panel.

Los del chat están en app/aplicacion/puertos.py; estos se separan porque cambian
por otras razones (escrituras, sesiones, correo, planillas). Cada etapa del panel
agrega aquí solo los puertos que usa.
"""

from types import TracebackType
from typing import Protocol, Self


class UnidadDeTrabajo(Protocol):
    """Una transacción: los cambios de varios repositorios se guardan juntos o
    no se guarda ninguno.

    Uso en un caso de uso:

        with unidad:
            ...                 # leer, validar con el dominio, guardar
            unidad.confirmar()  # sin esta llamada, todo se revierte

    Se revierte si el bloque lanza un error o si termina sin `confirmar()`. Así,
    olvidarse de confirmar deja la base como estaba, nunca a medias.
    """

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        error: BaseException | None,
        traza: TracebackType | None,
    ) -> None: ...

    def confirmar(self) -> None: ...
