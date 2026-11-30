import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal, Protocol

logger = logging.getLogger("uvicorn.error")

TemaConsulta = Literal["inicio", "pago_inicial"]

EstadoOferta = Literal[
    "programada",
    "inscripciones_abiertas",
    "inscripciones_cerradas",
    "en_curso",
    "finalizada",
    "cancelada",
]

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
    # una consulta, así que no llevan «¡Claro!» ni «¿Tienes otra duda…?».
    con_cierre: bool = True


def presentar_partes(partes: list[Parte], saludo: str | None = None) -> RespuestaConsulta:
    """Da el formato de atención a una o varias partes:
    - «¡Claro!» al inicio si la primera parte responde una consulta (o el saludo,
      si lo hay);
    - las aclaraciones van al final, porque terminan en una pregunta;
    - «¿Tienes otra duda…?» al final, salvo que haya una aclaración, un saludo
      sin consulta o una despedida."""
    aclaraciones = [p for p in partes if p.estado == "aclaracion_requerida"]
    otras = [p for p in partes if p.estado != "aclaracion_requerida"]
    textos = [p.texto for p in otras + aclaraciones]

    if saludo:
        textos[0] = f"{saludo} {textos[0]}"
    elif otras and otras[0].estado == "respondida" and otras[0].con_cierre:
        textos[0] = f"¡Claro! {textos[0]}"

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


def convocatoria_no_disponible(estado: EstadoOferta, tema: str) -> Parte | None:
    if estado == "cancelada":
        return Parte("convocatoria_no_disponible", "Esta versión del diplomado fue cancelada.")

    if estado == "finalizada":
        return Parte("convocatoria_no_disponible", "Esta versión del diplomado ya finalizó.")

    if tema in ("pago_inicial", "inscripcion") and estado in (
        "inscripciones_cerradas",
        "en_curso",
    ):
        return Parte(
            "convocatoria_no_disponible",
            "Las inscripciones para esta versión del diplomado están cerradas.",
        )

    return None


def unir_opciones(opciones: list[str], conjuncion: str = "y") -> str:
    if len(opciones) == 1:
        return opciones[0]
    return f"{', '.join(opciones[:-1])} {conjuncion} {opciones[-1]}"


def formatear_importe(importe: Decimal, moneda: str | None) -> str:
    """1000.00 BOB → «Bs 1.000,00» (separadores bolivianos)."""
    texto = f"{importe:,.2f}".translate(str.maketrans(",.", ".,"))
    simbolo = "Bs" if moneda == "BOB" else moneda
    return f"{simbolo} {texto}"


def formatear_fecha(fecha: date) -> str:
    return f"{fecha:%d/%m/%Y}"


# --- Consultas directas: fecha de inicio y pago inicial ----------------------


@dataclass(frozen=True)
class DatosConsulta:
    estado_oferta: EstadoOferta
    fecha_inicio: date | None
    planes_disponibles: list[str]
    # Campos del plan solicitado. Quedan en None si ningún plan coincide.
    plan: str | None
    pago_inicial: Decimal | None
    moneda: str | None
    pago_requerido: bool | None


class CatalogoConsultas(Protocol):
    def buscar(
        self, convocatoria_id: int, plan_pago: str | None
    ) -> DatosConsulta | None: ...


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
    datos = catalogo.buscar(
        convocatoria_id, plan_pago if tema == "pago_inicial" else None
    )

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
            return Parte("respondida", f"El diplomado inició el {fecha}.")

        return Parte("respondida", f"El inicio del diplomado está programado para el {fecha}.")

    if not datos.planes_disponibles:
        return Parte(
            "informacion_insuficiente",
            "Los planes de pago de esta versión están por confirmar.",
        )

    if datos.plan is None or datos.pago_inicial is None:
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


# --- Procedimiento de inscripción ----------------------------------------------


@dataclass(frozen=True)
class PerfilPostulante:
    codigo: str
    nombre: str


@dataclass(frozen=True)
class PasoProcedimiento:
    orden: int
    instruccion: str
    perfiles: list[str]  # vacío: aplica a todos los perfiles


@dataclass(frozen=True)
class PlanResumen:
    nombre: str
    pago_inicial: Decimal
    moneda: str


@dataclass(frozen=True)
class DatosInscripcion:
    estado_oferta: EstadoOferta
    perfiles: list[PerfilPostulante]
    pasos: list[PasoProcedimiento]
    planes: list[PlanResumen]
    formulario: str | None
    carrera: str | None
    director: str | None
    agenda: str | None


class CatalogoInscripcion(Protocol):
    def buscar_inscripcion(self, convocatoria_id: int) -> DatosInscripcion | None: ...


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

    pasos = [p for p in datos.pasos if not p.perfiles or elegido.codigo in p.perfiles]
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


# --- Consultas académicas con RAG --------------------------------------------


@dataclass(frozen=True)
class DatosModulo:
    orden: int
    nombre: str
    tipo: Literal["modulo", "trabajo_final"]
    descripcion: str | None


class CatalogoAcademico(Protocol):
    def estado_convocatoria(self, convocatoria_id: int) -> EstadoOferta | None: ...

    def buscar_modulo(
        self, convocatoria_id: int, orden: int
    ) -> DatosModulo | None: ...

    def listar_modulos(self, convocatoria_id: int) -> list[DatosModulo]: ...


@dataclass(frozen=True)
class Candidato:
    modulo: DatosModulo
    similitud: float


class BuscadorModulos(Protocol):
    def ordenar(
        self, pregunta: str, modulos: list[DatosModulo]
    ) -> list[Candidato]: ...


class BusquedaNoDisponible(RuntimeError):
    pass


@dataclass(frozen=True)
class RedaccionAcademica:
    respaldada: bool
    modulo_orden: int
    evidencia: str
    explicacion: str


class GeneradorAcademico(Protocol):
    def redactar(
        self, pregunta: str, fichas: list[DatosModulo]
    ) -> RedaccionAcademica: ...


class GeneracionNoDisponible(RuntimeError):
    pass


MINIMO_CARACTERES_EVIDENCIA = 15

SIN_PREGUNTA = "Escribe tu pregunta sobre los contenidos del diplomado."
FUERA_DE_ALCANCE = (
    "No encontré información sobre eso en los contenidos de los módulos del "
    "diplomado. Puedo ayudarte con lo que se aborda en cada módulo, la fecha de "
    "inicio o los planes de pago."
)
SIN_EVIDENCIA = (
    "Las descripciones de los módulos no detallan eso, así que no puedo "
    "confirmarlo. Puedo contarte de qué trata cada módulo o ayudarte con la fecha "
    "de inicio o los planes de pago."
)


def normalizar(texto: str) -> str:
    """Forma comparable de un texto: misma codificación Unicode, sin mayúsculas,
    con espacios simples y sin puntuación ni comillas en los extremos."""
    texto = unicodedata.normalize("NFC", texto).casefold()
    return " ".join(texto.split()).strip(" .,;:\"'«»“”")


def es_cita_textual(evidencia: str, descripcion: str) -> bool:
    cita = normalizar(evidencia)
    return len(cita) >= MINIMO_CARACTERES_EVIDENCIA and cita in normalizar(descripcion)


def presentar_modulo(modulo: DatosModulo) -> str:
    if modulo.tipo == "trabajo_final":
        return f"Esto corresponde al «{modulo.nombre}» del diplomado."
    return f"Esto se aborda en el módulo {modulo.orden}, «{modulo.nombre}»."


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

    # 1. Recuperación: qué fichas se le muestran al modelo.
    if orden is None:
        candidatos = buscador.ordenar(pregunta, catalogo.listar_modulos(convocatoria_id))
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

    # 3. Verificación: la respuesta solo se entrega si la cita existe en la ficha.
    elegida = next((f for f in fichas if f.orden == redaccion.modulo_orden), None)
    if not redaccion.respaldada:
        motivo = "el modelo indicó que las fichas no responden la pregunta"
    elif elegida is None:
        motivo = f"el modelo eligió una ficha que no se le entregó ({redaccion.modulo_orden})"
    elif not es_cita_textual(redaccion.evidencia, elegida.descripcion or ""):
        motivo = "la evidencia citada no aparece en la ficha"
    elif not redaccion.explicacion.strip():
        motivo = "la explicación llegó vacía"
    else:
        motivo = None

    if motivo is not None or elegida is None:
        logger.info("Respuesta académica descartada: %s", motivo)
        return Parte("informacion_insuficiente", SIN_EVIDENCIA)

    return Parte(
        "respondida",
        f"{presentar_modulo(elegida)} {redaccion.explicacion.strip()}",
    )
