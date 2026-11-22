import json
import logging
from functools import lru_cache
from time import perf_counter
from urllib.request import Request, urlopen

from app.consultas import BusquedaNoDisponible, Candidato, DatosModulo

logger = logging.getLogger("uvicorn.error")


class BusquedaSemantica:
    def __init__(self, url_base: str, modelo: str):
        self.url_base = url_base.rstrip("/")
        self.modelo = modelo

    def _vectorizar(self, textos: tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
        solicitud = Request(
            f"{self.url_base}/api/embed",
            data=json.dumps({"model": self.modelo, "input": textos}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urlopen(solicitud, timeout=90) as respuesta:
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
        return self._vectorizar(fichas)

    def ordenar(
        self, pregunta: str, modulos: list[DatosModulo]
    ) -> list[Candidato]:
        if not modulos:
            return []

        inicio = perf_counter()
        fichas = tuple(
            f"title: {modulo.nombre} | text: {modulo.descripcion}"
            for modulo in modulos
        )
        vectores = self._vectores_fichas(fichas)
        vector_pregunta, = self._vectorizar(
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