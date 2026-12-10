"""Consultas directas de fecha de inicio y pago inicial (endpoint de diagnóstico)."""

from typing import Literal

from app.aplicacion.formato import formatear_fecha, formatear_importe, unir_opciones
from app.aplicacion.puertos import CatalogoConsultas
from app.aplicacion.respuestas import (
    Parte,
    RespuestaConsulta,
    convocatoria_no_disponible,
    presentar_parte,
)

TemaConsulta = Literal["inicio", "pago_inicial"]


def atender_consulta(
    catalogo: CatalogoConsultas,
    convocatoria_id: int,
    tema: TemaConsulta,
    plan_pago: str,
) -> RespuestaConsulta | None:
    return presentar_parte(resolver_consulta(catalogo, convocatoria_id, tema, plan_pago))


def resolver_consulta(
    catalogo: CatalogoConsultas,
    convocatoria_id: int,
    tema: TemaConsulta,
    plan_pago: str,
) -> Parte | None:
    datos = catalogo.buscar(convocatoria_id, plan_pago if tema == "pago_inicial" else None)

    if datos is None:
        return None

    no_disponible = convocatoria_no_disponible(datos.estado_oferta, tema)
    if no_disponible is not None:
        return no_disponible

    if tema == "inicio":
        if datos.fecha_inicio is None:
            return Parte("informacion_insuficiente", "La fecha de inicio está por confirmar.")

        fecha = formatear_fecha(datos.fecha_inicio)
        if datos.estado_oferta == "en_curso":
            return Parte("respondida", f"El programa inició el {fecha}.")

        return Parte("respondida", f"El inicio del programa está programado para el {fecha}.")

    if not datos.planes_disponibles:
        return Parte(
            "informacion_insuficiente",
            "Los planes de pago de esta versión están por confirmar.",
        )

    if datos.plan is not None and datos.pago_inicial is None:
        # El plan publica solo el precio total (migración 24).
        return Parte("respondida", f"El plan {datos.plan} no tiene pago inicial: se publica solo el precio total.")

    if datos.plan is None:
        return Parte(
            "plan_no_encontrado",
            "No encontré un plan de pago con ese nombre. Los planes disponibles son: "
            f"{unir_opciones(datos.planes_disponibles)}.",
        )

    importe = formatear_importe(datos.pago_inicial, datos.moneda)
    respuesta = f"El pago inicial del plan {datos.plan} es de {importe}."

    if datos.pago_requerido:
        respuesta += " Este pago es un requisito para la inscripción."

    return Parte("respondida", respuesta)
