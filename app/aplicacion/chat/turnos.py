"""Turnos de atención: cuántos mensajes se atienden a la vez y en qué orden.

- Mensajes de conversaciones distintas (dos números de WhatsApp, dos pestañas de
  la página) se atienden EN PARALELO, cada uno en su propio hilo del servidor.
- Mensajes de una MISMA conversación se atienden DE A UNO y en orden de llegada:
  si alguien escribe tres mensajes seguidos, el segundo espera al primero. Así la
  conversación no se pisa (el estado del primero ya está guardado cuando se lee
  para el segundo). Antes, el segundo se rechazaba con un error.
- Un máximo de mensajes en curso protege a la base y a Ollama de una avalancha; el
  que no consigue lugar espera, y solo se rechaza si la espera supera el límite.

Todo vive en la memoria de un único proceso del servidor: con varios procesos
(uvicorn --workers) cada uno tendría sus propios turnos.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from app.aplicacion.errores import ChatOcupado


@dataclass
class _FilaConversacion:
    candado: threading.Lock = field(default_factory=threading.Lock)
    usuarios: int = 0  # mensajes de esta conversación en curso o esperando


class Turnos:
    def __init__(self, maximo_simultaneos: int, espera_maxima: float):
        self.espera_maxima = espera_maxima
        self._cupos = threading.BoundedSemaphore(maximo_simultaneos)
        self._filas: dict[str, _FilaConversacion] = {}
        self._registro = threading.Lock()

    @contextmanager
    def turno(self, conversacion: str) -> Iterator[None]:
        """`conversacion` identifica a quien escribe, por ejemplo «web:<sesión>» o
        «whatsapp:<número>»."""
        with self._registro:
            fila = self._filas.setdefault(conversacion, _FilaConversacion())
            fila.usuarios += 1
        try:
            if not fila.candado.acquire(timeout=self.espera_maxima):
                raise ChatOcupado("Tu mensaje anterior todavía se está respondiendo. Intenta en un momento.")
            try:
                if not self._cupos.acquire(timeout=self.espera_maxima):
                    raise ChatOcupado("El chatbot está atendiendo muchas consultas. Intenta en un momento.")
                try:
                    yield
                finally:
                    self._cupos.release()
            finally:
                fila.candado.release()
        finally:
            with self._registro:
                fila.usuarios -= 1
                if fila.usuarios == 0:
                    del self._filas[conversacion]  # no se acumulan conversaciones terminadas

    def en_espera(self) -> int:
        """Conversaciones con mensajes en curso o esperando (para registro y pruebas)."""
        with self._registro:
            return len(self._filas)
