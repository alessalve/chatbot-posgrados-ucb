"""Endpoint de diagnóstico /consultas: prueba cada caso de uso por separado.
Solo se publica fuera del piloto (PILOTO_PUBLICO=false)."""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.adaptadores.entrada.http.errores import servicios_disponibles
from app.aplicacion.consultas.academica import atender_consulta_academica
from app.aplicacion.consultas.fecha_y_pago import TemaConsulta, atender_consulta
from app.aplicacion.consultas.inscripcion import atender_inscripcion
from app.aplicacion.puertos import (
    BuscadorModulos,
    CatalogoAcademico,
    CatalogoConsultas,
    CatalogoInscripcion,
    GeneradorAcademico,
)
from app.aplicacion.respuestas import RespuestaConsulta


class SolicitudConsulta(BaseModel):
    convocatoria_id: int = Field(gt=0)
    tema: TemaConsulta
    plan_pago: str = Field(default="Regular", min_length=1)


class SolicitudModulo(BaseModel):
    convocatoria_id: int = Field(gt=0)
    tema: Literal["modulo"]
    modulo_orden: int | None = Field(default=None, gt=0)
    pregunta: str = Field(min_length=1)


class SolicitudInscripcion(BaseModel):
    convocatoria_id: int = Field(gt=0)
    tema: Literal["inscripcion"]
    # Código del perfil, por ejemplo "titulacion_diplomado". Sin perfil, el chatbot
    # pregunta cómo se inscribe la persona. Los perfiles válidos están en la base.
    perfil: str | None = None


# El campo «tema» decide qué modelo valida la solicitud, así un error de validación
# muestra solo los campos del tema enviado.
Solicitud = Annotated[
    SolicitudConsulta | SolicitudModulo | SolicitudInscripcion,
    Field(discriminator="tema"),
]


def crear_router_diagnostico(
    consultas: CatalogoConsultas,
    inscripcion: CatalogoInscripcion,
    academico: CatalogoAcademico,
    generador: GeneradorAcademico,
    buscador: BuscadorModulos,
    *,
    umbral_similitud: float,
    maximo_fichas: int,
) -> APIRouter:
    router = APIRouter()

    @router.post("/consultas")
    def consultar(solicitud: Solicitud) -> RespuestaConsulta:
        with servicios_disponibles():
            if isinstance(solicitud, SolicitudInscripcion):
                perfil = solicitud.perfil.strip() if solicitud.perfil else None
                respuesta = atender_inscripcion(inscripcion, solicitud.convocatoria_id, perfil)
            elif isinstance(solicitud, SolicitudModulo):
                respuesta = atender_consulta_academica(
                    academico,
                    generador,
                    solicitud.convocatoria_id,
                    solicitud.modulo_orden,
                    solicitud.pregunta,
                    buscador=buscador,
                    umbral_similitud=umbral_similitud,
                    maximo_fichas=maximo_fichas,
                )
            else:
                respuesta = atender_consulta(
                    consultas,
                    solicitud.convocatoria_id,
                    solicitud.tema,
                    solicitud.plan_pago.strip(),
                )

        if respuesta is None:
            raise HTTPException(status_code=404, detail="Convocatoria no encontrada.")
        return respuesta

    return router
