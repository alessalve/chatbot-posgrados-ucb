import os
from pathlib import Path
from typing import Literal

import psycopg
from dotenv import dotenv_values
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.adaptadores.ollama import OllamaAcademico
from app.adaptadores.postgres import CatalogoPostgres
from app.adaptadores.busqueda_semantica import BusquedaSemantica
from app.consultas import (
    GeneracionNoDisponible,
    RespuestaConsulta,
    TemaConsulta,
    atender_consulta,
    atender_consulta_academica,
    BusquedaNoDisponible,
)

raiz = Path(__file__).resolve().parent.parent
config = {**dotenv_values(raiz / ".env"), **os.environ}

app = FastAPI(title="Chatbot de Posgrados UCB")


class SolicitudConsulta(BaseModel):
    convocatoria_id: int = Field(gt=0)
    tema: TemaConsulta
    plan_pago: str = Field(default="Regular", min_length=1)


class SolicitudModulo(BaseModel):
    convocatoria_id: int = Field(gt=0)
    tema: Literal["modulo"]
    modulo_orden: int | None = Field(default=None, gt=0)
    pregunta: str = Field(min_length=1)


def conectar_postgres() -> psycopg.Connection:
    return psycopg.connect(
        host=config.get("POSTGRES_HOST", "127.0.0.1"),
        port=config.get("POSTGRES_PORT", "5432"),
        dbname=config["POSTGRES_DB"],
        user=config["POSTGRES_USER"],
        password=config["POSTGRES_PASSWORD"],
        connect_timeout=5,
    )


catalogo = CatalogoPostgres(conectar_postgres)
generador = OllamaAcademico(
    config.get("OLLAMA_URL") or "http://127.0.0.1:11434",
    config.get("OLLAMA_MODELO") or "qwen3.5:4b",
)
buscador_academico = BusquedaSemantica(
    config.get("OLLAMA_URL") or "http://127.0.0.1:11434",
    config.get("OLLAMA_MODELO_EMBEDDINGS") or "embeddinggemma",
)
# La escala de similitud depende del modelo de embeddings: si se cambia el modelo,
# hay que volver a calibrar el umbral con evaluacion/evaluar_rag.py.
umbral_similitud = float(config.get("RAG_UMBRAL_SIMILITUD") or "0.20")
maximo_fichas = int(config.get("RAG_MAXIMO_FICHAS") or "3")


@app.post("/consultas")
def consultar(solicitud: SolicitudConsulta | SolicitudModulo) -> RespuestaConsulta:
    try:
        if isinstance(solicitud, SolicitudModulo):
            respuesta = atender_consulta_academica(
                catalogo,
                generador,
                solicitud.convocatoria_id,
                solicitud.modulo_orden,
                solicitud.pregunta,
                buscador=buscador_academico,
                umbral_similitud=umbral_similitud,
                maximo_fichas=maximo_fichas,
            )
        else:
            respuesta = atender_consulta(
                catalogo,
                solicitud.convocatoria_id,
                solicitud.tema,
                solicitud.plan_pago.strip(),
            )
    except psycopg.OperationalError as error:
        raise HTTPException(
            status_code=503, detail="La base de datos no está disponible."
        ) from error
    except (GeneracionNoDisponible, BusquedaNoDisponible) as error:
        raise HTTPException(
            status_code=503, detail="El servicio local de Ollama no pudo responder."
        ) from error

    if respuesta is None:
        raise HTTPException(status_code=404, detail="Convocatoria no encontrada.")

    return respuesta