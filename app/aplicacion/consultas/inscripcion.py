"""Pasos y requisitos de inscripción según el perfil del postulante."""

import logging
import re

from app.aplicacion.consultas.contacto import describir_contacto, sin_informacion
from app.aplicacion.formato import formatear_importe, unir_opciones
from app.aplicacion.modelos import (
    ContactoInstitucional,
    DatosInscripcion,
    DatosTitulacion,
    PlanResumen,
)
from app.aplicacion.puertos import CatalogoInscripcion
from app.aplicacion.respuestas import (
    Parte,
    RespuestaConsulta,
    convocatoria_no_disponible,
    presentar_parte,
)
from app.dominio.contacto import CARGO_COORDINADOR, Contacto
from app.dominio.inscripcion import (
    PERFIL_TITULACION,
    PerfilPostulante,
    RequisitoDocumento,
    pasos_del_perfil,
    requisitos_por_condicion,
)

logger = logging.getLogger(__name__)

MARCADOR = re.compile(r"\{(\w+)\}")


def completar_instruccion(instruccion: str, valores: dict[str, str | None]) -> str | None:
    """Reemplaza {formulario}, {planes}, etc. por los datos de sus tablas.
    Si falta alguno de esos datos devuelve None: el paso no se muestra a medias."""
    faltantes = [m for m in MARCADOR.findall(instruccion) if not valores.get(m)]
    if faltantes:
        logger.warning("Paso con datos faltantes: %s", faltantes)
        return None
    return MARCADOR.sub(lambda coincidencia: valores[coincidencia.group(1)], instruccion)


def consultar_paso(datos: DatosInscripcion) -> str:
    return f"Para este paso, consulta con {describir_contacto(datos.contacto)}."


def describir_pagos_iniciales(planes: list[PlanResumen]) -> str | None:
    # Un plan que publica solo el precio total no tiene pago inicial (migración 24).
    con_inicial = [p for p in planes if p.pago_inicial is not None]
    if not con_inicial:
        return None
    return unir_opciones(
        [f"{formatear_importe(p.pago_inicial, p.moneda)} con el plan {p.nombre}" for p in con_inicial],
        conjuncion="o",
    )


def describir_coordinador(datos: DatosInscripcion) -> str | None:
    """«Coordinador de Ejemplo (coordinador de consultas del departamento, +591 70000000)»."""
    if not datos.coordinador:
        return None
    return describir_contacto(Contacto(datos.coordinador, CARGO_COORDINADOR, datos.coordinador_telefono))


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
    if elegido is None and perfil == PERFIL_TITULACION:
        # Titularse con este programa no es una opción registrada: no es un diplomado
        # o su carrera no tiene esos pasos (decisión del 09/12/2026).
        return sin_informacion(datos.contacto)
    if elegido is None:
        return Parte(
            "aclaracion_requerida",
            "Para indicarte los pasos, ¿cómo te vas a inscribir?\n"
            f"{menu_perfiles(datos.perfiles)}",
        )

    pasos = pasos_del_perfil(datos.pasos, datos.pasos_titulacion, elegido.codigo)
    if not pasos:
        return sin_informacion(datos.contacto)

    valores = {
        "formulario": datos.formulario,
        "director": datos.director,
        "carrera": datos.carrera,
        "responsable": datos.responsable,
        "coordinador": describir_coordinador(datos),
        "planes": describir_pagos_iniciales(datos.planes),
    }
    lista = "\n".join(
        f"{numero}. {completar_instruccion(paso.instruccion, valores) or consultar_paso(datos)}"
        for numero, paso in enumerate(pasos, 1)
    )
    # Los pasos de titulación vía diplomado son pasos de INSCRIPCIÓN (usar el diplomado
    # para titularse de la carrera). El trámite de titulación es otro tema: la guía.
    texto = f"Estos son los pasos para inscribirte con el perfil «{elegido.nombre}»:\n\n{lista}"
    return Parte("respondida", texto)


# --- Trámite de titulación (guía y contactos) ---------------------------------------------
# Decisión R1 (03/12/2026): el chat no dice en texto los pasos, documentos ni montos
# del trámite; envía la guía oficial (el PDF, como archivo adjunto) y los contactos
# exclusivos de titulación (decisión del 08/12/2026).


def formatear_telefono_institucional(contacto: ContactoInstitucional) -> str | None:
    """+59144000000 → «4000000» (un fijo, como lo publica la UCB). El interno telefónico
    no se publica: es de uso administrativo (migración 24)."""
    if not contacto.telefono:
        return None
    # Un fijo boliviano es +591, el código de área (un dígito) y siete dígitos.
    numero = contacto.telefono[5:] if contacto.telefono.startswith("+591") and len(contacto.telefono) == 12 \
        else contacto.telefono
    return numero


def describir_contacto_institucional(contacto: ContactoInstitucional) -> str:
    texto = contacto.nombre + (f", {contacto.cargo}" if contacto.cargo else "")
    medios = [m for m in (contacto.correo, formatear_telefono_institucional(contacto)) if m]
    if contacto.correo and len(medios) == 2:
        medios = [f"correo {medios[0]}", f"tel. {medios[1]}"]
    return f"• {texto}: {' · '.join(medios)}" if medios else f"• {texto}"


def describir_titulacion(titulacion: DatosTitulacion | None, contacto: Contacto | None) -> Parte:
    if titulacion is None or (titulacion.guia is None and not titulacion.contactos):
        return sin_informacion(contacto)
    bloques = []
    if titulacion.guia:
        bloques.append(
            f"Te envío la guía «{titulacion.guia.titulo}», con el procedimiento del trámite de titulación."
        )
    if titulacion.contactos:
        bloques.append(
            "Para consultas sobre el trámite de titulación:\n"
            + "\n".join(describir_contacto_institucional(c) for c in titulacion.contactos)
        )
    adjuntos = (titulacion.guia,) if titulacion.guia else ()
    return Parte("respondida", "\n\n".join(bloques), adjuntos=adjuntos)


def describir_requisito(requisito: RequisitoDocumento) -> str:
    texto = requisito.documento
    if requisito.detalle:
        texto += f" ({requisito.detalle[0].lower()}{requisito.detalle[1:]})"
    if requisito.plazo_entrega:
        texto += f". Plazo: {requisito.plazo_entrega}"
    if requisito.plantilla:
        texto += f". Te envío la plantilla «{requisito.plantilla}»"
    return f"• {texto}"


def resolver_requisitos(catalogo: CatalogoInscripcion, convocatoria_id: int) -> Parte | None:
    """Documentos de inscripción (institucionales), agrupados según la regla del dominio."""
    datos = catalogo.buscar_inscripcion(convocatoria_id)
    if datos is None:
        return None
    if not datos.requisitos:
        return sin_informacion(datos.contacto)

    indispensables, despues = requisitos_por_condicion(datos.requisitos)
    bloques = ["Para inscribirte necesitas estos documentos:"]
    if indispensables:
        bloques.append(
            "Indispensables (sin ellos no se acepta la inscripción):\n"
            + "\n".join(describir_requisito(r) for r in indispensables)
        )
    if despues:
        bloques.append(
            "También obligatorios, pero puedes entregarlos después:\n"
            + "\n".join(describir_requisito(r) for r in despues)
        )
    enlaces = []
    if datos.formulario:
        enlaces.append(f"Formulario de inscripción: {datos.formulario}")
    if datos.normas:
        enlaces.append(f"Normas Específicas de Postgrado, para firmar: {datos.normas}")
    if enlaces:
        bloques.append("\n".join(enlaces))
    return Parte("respondida", "\n\n".join(bloques), adjuntos=datos.plantillas)
