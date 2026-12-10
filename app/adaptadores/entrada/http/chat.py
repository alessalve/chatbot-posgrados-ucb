"""Chat en lenguaje natural para la página de prueba: /chat/mensajes y /chat/valoraciones."""

import secrets
from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from app.adaptadores.entrada.http.errores import servicios_disponibles
from app.aplicacion.chat.atencion import ServiciosChat, atender_mensaje, valorar_respuesta

CANAL = "web"
# FastAPI ejecuta cada solicitud en un hilo propio (las funciones son `def`, no
# `async def`), así varias conversaciones se atienden a la vez. El orden dentro de
# cada conversación y el máximo simultáneo los decide aplicacion/chat/turnos.py.


def verificador_de_clave(clave_prueba: str) -> Callable[..., None]:
    def verificar_clave(x_clave_prueba: Annotated[str | None, Header()] = None) -> None:
        if not clave_prueba:
            raise HTTPException(503, "Configura CLAVE_PRUEBA en .env para usar el chat.")
        if not x_clave_prueba or not secrets.compare_digest(
            x_clave_prueba.encode(), clave_prueba.encode()
        ):
            raise HTTPException(401, "Clave de acceso incorrecta.")

    return verificar_clave


Sesion = Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{8,64}$")]


class SolicitudMensaje(BaseModel):
    sesion: Sesion
    texto: str = Field(min_length=1, max_length=500)


class AdjuntoMensaje(BaseModel):
    """Un archivo enviado con la respuesta (por ejemplo, la guía de titulación en PDF)."""

    titulo: str
    nombre_archivo: str
    tipo_mime: str
    tamano_bytes: int
    url: str


class RespuestaMensaje(BaseModel):
    mensaje_id: int
    estado: str
    respuesta: str
    adjuntos: list[AdjuntoMensaje] = []


class SolicitudValoracion(BaseModel):
    sesion: Sesion
    mensaje_id: int = Field(gt=0)
    valoracion: Literal["correcta", "incorrecta"]
    comentario: str | None = Field(default=None, max_length=500)


def crear_router_chat(servicios: ServiciosChat, clave_prueba: str) -> APIRouter:
    router = APIRouter(prefix="/chat", dependencies=[Depends(verificador_de_clave(clave_prueba))])

    @router.post("/mensajes")
    def enviar_mensaje(solicitud: SolicitudMensaje) -> RespuestaMensaje:
        with servicios_disponibles():
            respuesta = atender_mensaje(servicios, CANAL, solicitud.sesion, solicitud.texto)
        return RespuestaMensaje(
            mensaje_id=respuesta.mensaje_id,
            estado=respuesta.estado,
            respuesta=respuesta.respuesta,
            adjuntos=[AdjuntoMensaje(**vars(a)) for a in respuesta.adjuntos],
        )

    @router.post("/valoraciones", status_code=204)
    def valorar(solicitud: SolicitudValoracion) -> None:
        with servicios_disponibles():
            guardada = valorar_respuesta(
                servicios.registro,
                CANAL,
                solicitud.sesion,
                solicitud.mensaje_id,
                solicitud.valoracion,
                solicitud.comentario,
            )
        if not guardada:
            raise HTTPException(404, "No se encontró esa respuesta en tu conversación.")

    return router
