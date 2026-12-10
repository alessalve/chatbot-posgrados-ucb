"""Punto de entrada de la API: `uvicorn app.main:app`.

Lee la configuración, arma los componentes (app/composicion.py) y publica los
adaptadores HTTP de entrada. No contiene reglas ni consultas.
"""

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.adaptadores.entrada.http.archivos import crear_router_archivos
from app.adaptadores.entrada.http.chat import crear_router_chat
from app.adaptadores.entrada.http.diagnostico import crear_router_diagnostico
from app.adaptadores.entrada.http.pagina import router as router_pagina
from app.composicion import construir, precalentar
from app.configuracion import Configuracion, cargar_configuracion


def configurar_registro() -> None:
    """Los mensajes de app.* se muestran en la consola con el formato de uvicorn."""
    registro = logging.getLogger("app")
    if not registro.handlers:
        manejador = logging.StreamHandler()
        manejador.setFormatter(logging.Formatter("%(levelname)s:     %(message)s"))
        registro.addHandler(manejador)
        registro.setLevel(logging.INFO)
        registro.propagate = False


def crear_app(config: Configuracion) -> FastAPI:
    componentes = construir(config)

    @asynccontextmanager
    async def ciclo_de_vida(_: FastAPI) -> AsyncIterator[None]:
        # El precalentamiento corre en otro hilo: el servidor acepta solicitudes de
        # inmediato y los modelos terminan de cargarse en segundo plano.
        if config.precalentar:
            threading.Thread(target=precalentar, args=(componentes,), daemon=True).start()
        yield

    aplicacion = FastAPI(
        title="Chatbot de Posgrados UCB",
        docs_url=None if config.piloto_publico else "/docs",
        redoc_url=None,
        openapi_url=None if config.piloto_publico else "/openapi.json",
        lifespan=ciclo_de_vida,
    )

    aplicacion.include_router(crear_router_chat(componentes.chat, config.clave_prueba))
    aplicacion.include_router(router_pagina)
    aplicacion.include_router(crear_router_archivos(componentes.archivos, config.almacenamiento))
    if not config.piloto_publico:
        aplicacion.include_router(
            crear_router_diagnostico(
                componentes.oferta,
                componentes.inscripcion,
                componentes.academico,
                componentes.generador,
                componentes.buscador,
                umbral_similitud=config.umbral_similitud,
                maximo_fichas=config.maximo_fichas,
            )
        )
    return aplicacion


configurar_registro()
app = crear_app(cargar_configuracion())
