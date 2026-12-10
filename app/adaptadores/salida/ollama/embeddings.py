"""Búsqueda semántica con EmbeddingGemma: implementa BuscadorModulos."""

import json
import logging
from functools import lru_cache
from time import perf_counter
from urllib.request import Request, urlopen

from app.aplicacion.errores import BusquedaNoDisponible
from app.aplicacion.modelos import Candidato
from app.dominio.academico import DatosModulo

logger = logging.getLogger(__name__)


class BusquedaSemantica:
    def __init__(self, url_base: str, modelo: str, *, keep_alive: str = "2h"):
        self.url_base = url_base.rstrip("/")
        self.modelo = modelo
        # Igual que con Qwen: sin keep_alive, Ollama descarga el modelo a los 5 minutos.
        self.keep_alive = keep_alive

    def vectorizar(
        self, textos: tuple[str, ...], timeout: float = 90
    ) -> tuple[tuple[float, ...], ...]:
        solicitud = Request(
            f"{self.url_base}/api/embed",
            data=json.dumps(
                {"model": self.modelo, "input": textos, "keep_alive": self.keep_alive}
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urlopen(solicitud, timeout=timeout) as respuesta:
                datos = json.load(respuesta)["embeddings"]
            vectores = tuple(tuple(float(valor) for valor in vector) for vector in datos)
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise BusquedaNoDisponible("Ollama no pudo generar los embeddings.") from error

        if len(vectores) != len(textos) or any(not vector for vector in vectores):
            raise BusquedaNoDisponible("Ollama devolvió embeddings incompletos.")

        return vectores

    @lru_cache(maxsize=8)
    def _vectores_fichas(
        self, fichas: tuple[str, ...]
    ) -> tuple[tuple[float, ...], ...]:
        # Los vectores de los módulos se calculan una vez y quedan en memoria; si una
        # descripción cambia en la base, el texto cambia y se vuelven a calcular.
        return self.vectorizar(fichas, timeout=300)

    @staticmethod
    def _fichas(modulos: list[DatosModulo]) -> tuple[str, ...]:
        # Nombre y descripción juntos (decisión del 09/12/2026). Solo llegan módulos con
        # descripción: el nombre solo no basta para comparar. Medido el 09/12/2026 en
        # los tres programas con descripciones: 30/30 módulos correctos en primer lugar.
        # Con solo la descripción también 30/30, pero el RAG completo perdía preguntas
        # que solo nombra el título («Pruebas de Penetración»): 11/15 frente a 14/15.
        return tuple(f"title: {m.nombre} | text: {m.descripcion}" for m in modulos)

    def precalentar(self, modulos: list[DatosModulo]) -> None:
        """Carga el modelo y deja calculados los vectores de los módulos."""
        if modulos:
            self._vectores_fichas(self._fichas(modulos))

    def ordenar(
        self, pregunta: str, modulos: list[DatosModulo]
    ) -> list[Candidato]:
        if not modulos:
            return []

        inicio = perf_counter()
        vectores = self._vectores_fichas(self._fichas(modulos))
        vector_pregunta, = self.vectorizar(
            (f"task: search result | query: {pregunta}",)
        )

        if any(len(vector) != len(vector_pregunta) for vector in vectores):
            raise BusquedaNoDisponible("Los embeddings tienen dimensiones distintas.")

        # Ollama devuelve vectores de norma 1, así que el producto punto
        # equivale a la similitud coseno.
        candidatos = sorted(
            (
                Candidato(modulo, sum(a * b for a, b in zip(vector_pregunta, vector)))
                for modulo, vector in zip(modulos, vectores)
            ),
            key=lambda candidato: candidato.similitud,
            reverse=True,
        )

        logger.info(
            "Candidatos: %s | búsqueda: %.0f ms",
            ", ".join(
                f"{c.modulo.orden}={c.similitud:.3f}" for c in candidatos[:3]
            ),
            (perf_counter() - inicio) * 1000,
        )
        return candidatos