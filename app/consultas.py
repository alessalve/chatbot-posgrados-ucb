import logging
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
]

CIERRE = "¿Tienes otra duda con la que pueda ayudarte?"


@dataclass(frozen=True)
class RespuestaConsulta:
    estado: EstadoRespuesta
    respuesta: str


def presentar(estado: EstadoRespuesta, texto: str) -> RespuestaConsulta:
    """Da el formato de atención: saludo cuando hay respuesta y cierre siempre."""
    if estado == "respondida":
        texto = f"¡Claro! {texto}"
    return RespuestaConsulta(estado, f"{texto}\n\n{CIERRE}")


def convocatoria_no_disponible(
    estado: EstadoOferta, tema: str
) -> RespuestaConsulta | None:
    if estado == "cancelada":
        return presentar(
            "convocatoria_no_disponible", "Esta versión del diplomado fue cancelada."
        )

    if estado == "finalizada":
        return presentar(
            "convocatoria_no_disponible", "Esta versión del diplomado ya finalizó."
        )

    if tema == "pago_inicial" and estado in ("inscripciones_cerradas", "en_curso"):
        return presentar(
            "convocatoria_no_disponible",
            "Las inscripciones para esta versión del diplomado están cerradas.",
        )

    return None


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


def unir_opciones(opciones: list[str]) -> str:
    if len(opciones) == 1:
        return opciones[0]
    return f"{', '.join(opciones[:-1])} y {opciones[-1]}"


def atender_consulta(
    catalogo: CatalogoConsultas,
    convocatoria_id: int,
    tema: TemaConsulta,
    plan_pago: str,
) -> RespuestaConsulta | None:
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
            return presentar(
                "informacion_insuficiente", "La fecha de inicio está por confirmar."
            )

        fecha = f"{datos.fecha_inicio:%d/%m/%Y}"
        if datos.estado_oferta == "en_curso":
            return presentar("respondida", f"El diplomado inició el {fecha}.")

        return presentar(
            "respondida", f"El inicio del diplomado está programado para el {fecha}."
        )

    if not datos.planes_disponibles:
        return presentar(
            "informacion_insuficiente",
            "Los planes de pago de esta versión están por confirmar.",
        )

    if datos.plan is None or datos.pago_inicial is None:
        return presentar(
            "plan_no_encontrado",
            "No encontré un plan de pago con ese nombre. Los planes disponibles son: "
            f"{unir_opciones(datos.planes_disponibles)}.",
        )

    importe = f"{datos.pago_inicial:,.2f}".translate(str.maketrans(",.", ".,"))
    moneda = "Bs" if datos.moneda == "BOB" else datos.moneda
    respuesta = f"El pago inicial del plan {datos.plan} es de {moneda} {importe}."

    if datos.pago_requerido:
        respuesta += " Este pago es un requisito para la inscripción."

    return presentar("respondida", respuesta)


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
    estado = catalogo.estado_convocatoria(convocatoria_id)
    if estado is None:
        return None

    no_disponible = convocatoria_no_disponible(estado, "modulo")
    if no_disponible is not None:
        return no_disponible

    pregunta = " ".join(pregunta.strip().strip("¿?¡!").split())
    if not pregunta:
        return presentar("informacion_insuficiente", SIN_PREGUNTA)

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
        return presentar("informacion_insuficiente", FUERA_DE_ALCANCE)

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
        return presentar("informacion_insuficiente", SIN_EVIDENCIA)

    return presentar(
        "respondida",
        f"{presentar_modulo(elegida)} {redaccion.explicacion.strip()}",
    )
