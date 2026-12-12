"""Punto de entrada de la API: `uvicorn app.main:app`.

Lee la configuración, arma los componentes (app/composicion.py) y publica los
adaptadores HTTP de entrada. No contiene reglas ni consultas.
"""

import logging
import re
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI

from app.adaptadores.entrada.http.archivos import crear_router_archivos
from app.adaptadores.entrada.http.chat import crear_router_chat
from app.adaptadores.entrada.http.diagnostico import crear_router_diagnostico
from app.adaptadores.entrada.http.pagina import router as router_pagina
from app.adaptadores.entrada.panel import instalar_panel
from app.composicion import Componentes, construir, precalentar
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


class OcultarEnlacesDeAcceso(logging.Filter):
    """El registro de accesos de uvicorn escribe cada dirección pedida. Las de activación
    llevan un token de un solo uso (/panel/acceso/<token>): se reemplaza por «…» para que
    el token no quede guardado en los registros."""

    PATRON = re.compile(r"(/panel/acceso/)[^\s\"?]+")

    def filter(self, registro: logging.LogRecord) -> bool:
        if isinstance(registro.args, tuple):
            registro.args = tuple(
                self.PATRON.sub(r"\1…", valor) if isinstance(valor, str) else valor
                for valor in registro.args
            )
        return True


logging.getLogger("uvicorn.access").addFilter(OcultarEnlacesDeAcceso())

CADA_CUANTO_DEPURAR = timedelta(days=1)


def depurar_periodicamente(componentes: Componentes, detener: threading.Event) -> None:
    """Depura las conversaciones al arrancar y luego una vez al día (migración 26).
    Un fallo (por ejemplo, la base caída un momento) se registra y se reintenta al día
    siguiente: no detiene el chat."""
    registro = logging.getLogger("app.depuracion")
    while True:
        try:
            componentes.registro.depurar()
            registro.info("Conversaciones depuradas (textos de más de 30 días).")
        except Exception:  # noqa: BLE001 — se reintenta en la siguiente vuelta
            registro.exception("No se pudo depurar las conversaciones.")
        try:
            componentes.registro.depurar_accesos()
            registro.info("Accesos depurados.")
        except Exception:
            registro.exception("No se pudieron depurar los accesos.")
        if detener.wait(CADA_CUANTO_DEPURAR.total_seconds()):
            return


def crear_app(config: Configuracion) -> FastAPI:
    componentes = construir(config)

    @asynccontextmanager
    async def ciclo_de_vida(_: FastAPI) -> AsyncIterator[None]:
        # El precalentamiento corre en otro hilo: el servidor acepta solicitudes de
        # inmediato y los modelos terminan de cargarse en segundo plano.
        if config.precalentar:
            threading.Thread(target=precalentar, args=(componentes,), daemon=True).start()
        detener = threading.Event()
        threading.Thread(target=depurar_periodicamente, args=(componentes, detener), daemon=True).start()
        yield
        detener.set()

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
    # Con HTTPS (producción) las cookies del panel son Secure y llevan el prefijo __Host-.
    panel = componentes.panel
    instalar_panel(aplicacion, acceso=panel.acceso, usuarios=panel.usuarios,
                   convocatorias=panel.convocatorias, programas=panel.programas,
                   academicos=panel.academicos, docentes=panel.docentes,
                   planes=panel.planes, medios_pago=panel.medios_pago, descuentos=panel.descuentos,
                   inscripcion=panel.inscripcion, titulacion=panel.titulacion, perfiles=panel.perfiles,
                   contactos=panel.contactos, archivos=panel.archivos, qr_pago=panel.qr_pago,
                   enlaces=panel.enlaces, interesados=panel.interesados, planillas=panel.planillas,
                   cookies_seguras=config.url_publica.startswith("https://"))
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
