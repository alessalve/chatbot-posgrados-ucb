"""Formato de atención: cómo se arma el mensaje que recibe el interesado."""

from dataclasses import dataclass
from typing import Literal

from app.dominio.oferta import EstadoOferta, MotivoNoDisponible, motivo_no_disponible

EstadoRespuesta = Literal[
    "respondida",
    "informacion_insuficiente",
    "plan_no_encontrado",
    "convocatoria_no_disponible",
    "aclaracion_requerida",
]

CIERRE = "¿Tienes otra duda con la que pueda ayudarte?"


@dataclass(frozen=True)
class RespuestaConsulta:
    estado: EstadoRespuesta
    respuesta: str


@dataclass(frozen=True)
class Parte:
    """Respuesta a un solo tema, todavía sin el formato de atención.
    Un mensaje con dos preguntas produce dos partes que se presentan juntas."""

    estado: EstadoRespuesta
    texto: str
    # False en saludos y despedidas: ya traen su propio cierre y no responden
    # una consulta, así que no llevan «¿Tienes otra duda…?».
    con_cierre: bool = True


def presentar_partes(partes: list[Parte], saludo: str | None = None) -> RespuestaConsulta:
    """Da el formato de atención a una o varias partes:
    - el saludo al inicio, solo si la persona saludó;
    - las aclaraciones van al final, porque terminan en una pregunta;
    - «¿Tienes otra duda…?» al final, salvo que haya una aclaración, un saludo
      sin consulta o una despedida."""
    aclaraciones = [p for p in partes if p.estado == "aclaracion_requerida"]
    otras = [p for p in partes if p.estado != "aclaracion_requerida"]
    textos = [p.texto for p in otras + aclaraciones]

    if saludo:
        textos[0] = f"{saludo} {textos[0]}"

    cuerpo = "\n\n".join(textos)
    if not aclaraciones and all(p.con_cierre for p in partes):
        cuerpo = f"{cuerpo}\n\n{CIERRE}"

    if aclaraciones:
        estado: EstadoRespuesta = "aclaracion_requerida"
    elif any(p.estado == "respondida" for p in otras):
        estado = "respondida"
    else:
        estado = otras[0].estado
    return RespuestaConsulta(estado, cuerpo)


def presentar(estado: EstadoRespuesta, texto: str) -> RespuestaConsulta:
    return presentar_partes([Parte(estado, texto)])


def presentar_parte(parte: Parte | None) -> RespuestaConsulta | None:
    return None if parte is None else presentar_partes([parte])


MENSAJES_NO_DISPONIBLE: dict[MotivoNoDisponible, str] = {
    "no_publicada": "Esta versión del diplomado todavía no está publicada.",
    "cancelada": "Esta versión del diplomado fue cancelada.",
    "finalizada": "Esta versión del diplomado ya finalizó.",
    "inscripciones_cerradas": "Las inscripciones para esta versión del diplomado están cerradas.",
}


def convocatoria_no_disponible(estado: EstadoOferta, tema: str) -> Parte | None:
    """La regla está en el dominio (motivo_no_disponible); aquí solo se redacta."""
    motivo = motivo_no_disponible(estado, tema)
    if motivo is None:
        return None
    return Parte("convocatoria_no_disponible", MENSAJES_NO_DISPONIBLE[motivo])
