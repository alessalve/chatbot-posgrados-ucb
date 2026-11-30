"""Pasos de inscripción según el perfil del postulante."""

import logging
import re

from app.aplicacion.formato import formatear_importe, unir_opciones
from app.aplicacion.modelos import PlanResumen
from app.aplicacion.puertos import CatalogoInscripcion
from app.aplicacion.respuestas import (
    Parte,
    RespuestaConsulta,
    convocatoria_no_disponible,
    presentar_parte,
)
from app.dominio.inscripcion import PerfilPostulante, pasos_del_perfil

logger = logging.getLogger(__name__)

POR_CONFIRMAR = "(por confirmar)"
MARCADOR = re.compile(r"\{(\w+)\}")


def completar_instruccion(instruccion: str, valores: dict[str, str | None]) -> str:
    """Reemplaza {formulario}, {planes}, etc. por los datos de sus tablas.
    Un dato que todavía no está cargado se muestra como «(por confirmar)»."""

    def reemplazar(coincidencia: re.Match[str]) -> str:
        valor = valores.get(coincidencia.group(1))
        if not valor:
            logger.warning("Paso con dato faltante: {%s}", coincidencia.group(1))
            return POR_CONFIRMAR
        return valor

    return MARCADOR.sub(reemplazar, instruccion)


def describir_pagos_iniciales(planes: list[PlanResumen]) -> str | None:
    if not planes:
        return None
    return unir_opciones(
        [f"{formatear_importe(p.pago_inicial, p.moneda)} con el plan {p.nombre}" for p in planes],
        conjuncion="o",
    )


def menu_perfiles(perfiles: list[PerfilPostulante]) -> str:
    return "\n".join(f"{i}. {p.nombre}" for i, p in enumerate(perfiles, 1))


def atender_inscripcion(
    catalogo: CatalogoInscripcion,
    convocatoria_id: int,
    perfil: str | None,
) -> RespuestaConsulta | None:
    return presentar_parte(resolver_inscripcion(catalogo, convocatoria_id, perfil))


def resolver_inscripcion(
    catalogo: CatalogoInscripcion,
    convocatoria_id: int,
    perfil: str | None,
) -> Parte | None:
    datos = catalogo.buscar_inscripcion(convocatoria_id)
    if datos is None:
        return None

    no_disponible = convocatoria_no_disponible(datos.estado_oferta, "inscripcion")
    if no_disponible is not None:
        return no_disponible

    elegido = next((p for p in datos.perfiles if p.codigo == perfil), None)
    if elegido is None:
        return Parte(
            "aclaracion_requerida",
            "Para indicarte los pasos, ¿cómo te vas a inscribir?\n"
            f"{menu_perfiles(datos.perfiles)}",
        )

    pasos = pasos_del_perfil(datos.pasos, elegido.codigo)
    if not pasos:
        return Parte(
            "informacion_insuficiente",
            "Los pasos de inscripción de esta versión están por confirmar.",
        )

    valores = {
        "formulario": datos.formulario,
        "agenda": datos.agenda,
        "director": datos.director,
        "carrera": datos.carrera,
        "planes": describir_pagos_iniciales(datos.planes),
    }
    lista = "\n".join(
        f"{numero}. {completar_instruccion(paso.instruccion, valores)}"
        for numero, paso in enumerate(pasos, 1)
    )
    return Parte(
        "respondida",
        f"Estos son los pasos para inscribirte con el perfil «{elegido.nombre}»:\n\n{lista}",
    )
