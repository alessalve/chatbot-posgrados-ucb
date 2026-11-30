"""Detección de temas con EmbeddingGemma: implementa ClasificadorTemas."""

import logging
from collections.abc import Callable

from app.aplicacion.errores import BusquedaNoDisponible

logger = logging.getLogger(__name__)

Vectorizar = Callable[[tuple[str, ...]], tuple[tuple[float, ...], ...]]

# Prefijo de EmbeddingGemma para clasificación. Midió 23/25 aciertos frente a 22/25
# con el prefijo de similitud de oraciones (22/11/2026).
PREFIJO = "task: classification | query: "


class ClasificadorTemasEmbeddings:
    """Compara el mensaje con frases de ejemplo de cada tema.
    El puntaje de un tema es la mayor similitud entre sus ejemplos."""

    def __init__(self, vectorizar: Vectorizar, ejemplos: dict[str, list[str]]):
        self.vectorizar = vectorizar
        self.ejemplos = ejemplos
        self._vectores: list[tuple[str, tuple[float, ...]]] | None = None

    def precalentar(self) -> None:
        """Calcula los vectores de las frases de ejemplo al arrancar el servidor, para
        que el primer mensaje no pague ese costo (era la causa de 4–5 s en el piloto)."""
        self._vectores_ejemplos()

    def _vectores_ejemplos(self) -> list[tuple[str, tuple[float, ...]]]:
        # Se calculan una sola vez: al precalentar o en la primera consulta.
        if self._vectores is None:
            temas = [tema for tema, frases in self.ejemplos.items() for _ in frases]
            frases = tuple(PREFIJO + f for frases in self.ejemplos.values() for f in frases)
            self._vectores = list(zip(temas, self.vectorizar(frases)))
        return self._vectores

    def puntuar(self, texto: str) -> dict[str, float]:
        ejemplos = self._vectores_ejemplos()
        (vector,) = self.vectorizar((PREFIJO + texto,))
        if any(len(v) != len(vector) for _, v in ejemplos):
            raise BusquedaNoDisponible("Los embeddings tienen dimensiones distintas.")

        puntajes: dict[str, float] = {}
        for tema, ejemplo in ejemplos:
            similitud = sum(a * b for a, b in zip(vector, ejemplo))
            puntajes[tema] = max(puntajes.get(tema, -1.0), similitud)

        mejores = sorted(puntajes.items(), key=lambda par: par[1], reverse=True)[:2]
        logger.info(
            "Temas: %s | %s",
            ", ".join(f"{t}={p:.3f}" for t, p in mejores),
            texto[:80],
        )
        return puntajes
