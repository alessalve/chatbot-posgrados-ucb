"""Consultas sobre el contenido académico (módulos, diplomados), con RAG (recuperación,
generación y verificación)."""

import logging

from app.aplicacion.consultas.indice_modulos import IndiceModulos
from app.aplicacion.puertos import BuscadorModulos, CatalogoAcademico, GeneradorAcademico
from app.aplicacion.respuestas import (
    Derivacion,
    Parte,
    RespuestaConsulta,
    convocatoria_no_disponible,
    presentar_parte,
)
from app.dominio.academico import DatosModulo, revisar_redaccion

logger = logging.getLogger(__name__)

SIN_PREGUNTA = "Escribe tu pregunta sobre el contenido académico del programa."
# Ningún módulo se parece a la pregunta: suele ser un tema ajeno al diplomado
# («¿hay estacionamiento?»), así que no se deriva automáticamente, pero se ofrece.
FUERA_DE_ALCANCE = (
    "No encontré información sobre eso en el contenido académico del programa. "
    "Puedo ayudarte con lo que se aborda en cada módulo, la fecha de "
    "inicio o los planes de pago. Si necesitas que una persona te responda, escribe "
    "«quiero hablar con una persona»."
)
# Hay módulos relacionados, pero sus descripciones no permiten confirmar la respuesta:
# la consulta queda fuera del límite del chatbot y corresponde al responsable académico.
# En el chat se deriva (ver aplicacion/chat/seguimiento.py); este texto es para el
# endpoint de diagnóstico, que no deriva.
DERIVAR_ACADEMICA = Derivacion("fuera_de_limite", "academica")
SIN_EVIDENCIA = (
    "Las descripciones de los módulos no detallan eso, así que no puedo "
    "confirmarlo. Puedo contarte de qué trata cada módulo o ayudarte con la fecha "
    "de inicio o los planes de pago."
)


def presentar_modulo(modulo: DatosModulo) -> str:
    """Un módulo se nombra con su número; un diplomado de una maestría o el trabajo
    final, por su nombre."""
    if modulo.tipo == "modulo":
        return f"Esto se aborda en el módulo {modulo.orden}, «{modulo.nombre}»."
    return f"Esto se aborda en el «{modulo.nombre}»."


def presentar_coincidencias(modulos: list[DatosModulo]) -> str:
    """Respuesta extractiva: el texto sale tal cual de la descripción de la base."""
    if len(modulos) == 1:
        modulo = modulos[0]
        return f"{presentar_modulo(modulo)} {modulo.descripcion.strip()}"
    lineas = "\n".join(
        f"• Módulo {m.orden}, «{m.nombre}»: {m.descripcion.strip()}"
        if m.tipo == "modulo"
        else f"• «{m.nombre}»: {m.descripcion.strip()}"
        for m in modulos
    )
    return f"Esto se aborda en estas partes del programa:\n{lineas}"


def atender_consulta_academica(
    catalogo: CatalogoAcademico,
    generador: GeneradorAcademico,
    convocatoria_id: int,
    orden: int | None,
    pregunta: str,
    *,
    buscador: BuscadorModulos,
    umbral_similitud: float,
    maximo_fichas: int,
) -> RespuestaConsulta | None:
    return presentar_parte(
        resolver_consulta_academica(
            catalogo,
            generador,
            convocatoria_id,
            orden,
            pregunta,
            buscador=buscador,
            umbral_similitud=umbral_similitud,
            maximo_fichas=maximo_fichas,
        )
    )


def resolver_consulta_academica(
    catalogo: CatalogoAcademico,
    generador: GeneradorAcademico,
    convocatoria_id: int,
    orden: int | None,
    pregunta: str,
    *,
    buscador: BuscadorModulos,
    umbral_similitud: float,
    maximo_fichas: int,
) -> Parte | None:
    estado = catalogo.estado_convocatoria(convocatoria_id)
    if estado is None:
        return None

    no_disponible = convocatoria_no_disponible(estado, "modulo")
    if no_disponible is not None:
        return no_disponible

    pregunta = " ".join(pregunta.strip().strip("¿?¡!").split())
    if not pregunta:
        return Parte("informacion_insuficiente", SIN_PREGUNTA)

    # 0. Coincidencia literal en el índice invertido: si la pregunta usa las mismas
    #    palabras que la malla, se responde con la descripción, sin embeddings ni Qwen.
    if orden is None:
        modulos = catalogo.listar_modulos(convocatoria_id)
        literales = IndiceModulos(modulos).buscar(pregunta)
        if literales:
            logger.info("Respuesta por coincidencia literal: módulos %s", [m.orden for m in literales])
            return Parte("respondida", presentar_coincidencias(literales))

    # 1. Recuperación: qué fichas se le muestran al modelo.
    if orden is None:
        candidatos = buscador.ordenar(pregunta, modulos)
        fichas = [c.modulo for c in candidatos if c.similitud >= umbral_similitud]
        fichas = fichas[:maximo_fichas]
    else:
        modulo = catalogo.buscar_modulo(convocatoria_id, orden)
        fichas = [modulo] if modulo is not None else []

    fichas = [f for f in fichas if f.descripcion and f.descripcion.strip()]
    if not fichas:
        logger.info("Sin fichas sobre el umbral para: %s", pregunta)
        return Parte("informacion_insuficiente", FUERA_DE_ALCANCE)

    # 2. Generación: el modelo elige la ficha, cita la evidencia y redacta.
    redaccion = generador.redactar(pregunta, fichas)

    # 3. Verificación (regla del dominio): solo se entrega si la cita existe en la ficha.
    elegida, motivo = revisar_redaccion(redaccion, fichas)
    if elegida is None:
        logger.info("Respuesta académica descartada: %s", motivo)
        return Parte("informacion_insuficiente", SIN_EVIDENCIA, derivacion=DERIVAR_ACADEMICA)

    return Parte(
        "respondida",
        f"{presentar_modulo(elegida)} {redaccion.explicacion.strip()}",
    )
