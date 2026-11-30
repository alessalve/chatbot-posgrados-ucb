"""Caso de uso de atención de mensajes.

Recibe el texto de un mensaje, conserva el contexto de la conversación
(convocatoria y perfil elegidos), infiere de qué tema habla la persona y llama
a los casos de uso de consulta. El interesado nunca elige un «tema»: el
chatbot lo detecta.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from time import perf_counter
from typing import Literal

from app.aplicacion.chat.seguimiento import (
    aplicar_derivaciones,
    registrar_interes,
    responder_datos_contacto,
)
from app.aplicacion.chat.temas import INTERES_FUTURO
from app.aplicacion.chat.turnos import Turnos
from app.aplicacion.respuestas import Derivacion
from app.aplicacion.texto import sin_tildes
from app.aplicacion.errores import BusquedaNoDisponible, GeneracionNoDisponible
from app.aplicacion.chat.interpretacion import (
    detectar_docentes,
    detectar_perfil,
    detectar_programas,
    detectar_temas,
    elegir_perfil,
    numero_de_opcion,
    pide_dato_concreto,
)
from app.aplicacion.consultas.academica import resolver_consulta_academica
from app.aplicacion.consultas.ficha import (
    describir_docentes,
    describir_docentes_nombrados,
    describir_fechas,
    describir_general,
    describir_inversion,
    describir_malla,
    describir_medios_pago,
    describir_modalidad,
    describir_descuentos,
    describir_programas,
    describir_publico,
    no_disponible,
    titulo,
)
from app.aplicacion.consultas.inscripcion import resolver_inscripcion
from app.aplicacion.modelos import ConvocatoriaVigente, FichaConvocatoria
from app.aplicacion.puertos import (
    BuscadorModulos,
    CatalogoAcademico,
    CatalogoInscripcion,
    CatalogoOferta,
    ClasificadorTemas,
    GeneradorAcademico,
    RegistroConversaciones,
    RegistroInteresados,
)
from app.aplicacion.respuestas import Parte, presentar_partes
from app.dominio.conversacion import Conversacion

logger = logging.getLogger(__name__)

CAPACIDADES = (
    "Puedo ayudarte con información general, a quién está dirigido, fechas, modalidad, "
    "inversión y formas de pago, pasos de inscripción, docentes y contenidos de los módulos. "
    "Si necesitas a una persona, derivo tu consulta al coordinador de posgrado."
)
NO_ENTENDIDO = f"No estoy seguro de haber entendido tu consulta. {CAPACIDADES}"
NUMERO_SIN_OPCIONES = f"No tengo opciones pendientes para elegir con un número. {CAPACIDADES}"
SIN_CONVOCATORIAS = "En este momento no hay programas con inscripciones abiertas."
REQUISITOS_POR_CONFIRMAR = (
    "La lista de documentos requeridos para esta versión está por confirmar."
)
CONTENIDOS_NO_DISPONIBLES = (
    "En este momento no puedo revisar los contenidos de los módulos porque hay muchas "
    "consultas. Intenta de nuevo en unos segundos."
)


@dataclass(frozen=True)
class ServiciosChat:
    """Los puertos y parámetros que necesita la atención; se arman en app/composicion.py."""

    registro: RegistroConversaciones
    oferta: CatalogoOferta
    inscripcion: CatalogoInscripcion
    academico: CatalogoAcademico
    clasificador: ClasificadorTemas
    buscador: BuscadorModulos
    generador: GeneradorAcademico
    interesados: RegistroInteresados
    umbral_tema: float
    umbral_similitud: float
    maximo_fichas: int
    # Orden por conversación y máximo de mensajes en curso (ver turnos.py).
    turnos: Turnos = field(default_factory=lambda: Turnos(maximo_simultaneos=10, espera_maxima=60))


@dataclass(frozen=True)
class RespuestaChat:
    mensaje_id: int
    estado: str
    respuesta: str
    temas: list[str]


def menu_convocatorias(convocatorias: list[ConvocatoriaVigente]) -> str:
    return "\n".join(
        f"{i}. {c.programa} ({c.numero_version}.ª versión)"
        for i, c in enumerate(convocatorias, 1)
    )


# --- Respuesta por tema --------------------------------------------------------------
# Cada tema tiene una función con la misma forma. Para agregar un tema se agregan
# sus ejemplos en temas.py y su función en RESPUESTAS_POR_TEMA, sin tocar el flujo.

RespuestaTema = Callable[[ServiciosChat, Conversacion, FichaConvocatoria, str], Parte]


def desde_ficha(
    describir: Callable[[FichaConvocatoria], Parte], tema_estado: str
) -> RespuestaTema:
    """Tema que se responde con la ficha, si el estado de la oferta lo permite."""

    def responder(s, conversacion, ficha, texto):
        return no_disponible(ficha, tema_estado) or describir(ficha)

    return responder


def por_confirmar(texto: str) -> RespuestaTema:
    """Tema cuyo dato todavía no está cargado en la base."""

    def responder(s, conversacion, ficha, consulta):
        return Parte("informacion_insuficiente", texto)

    return responder


def responder_inscripcion(
    s: ServiciosChat, conversacion: Conversacion, ficha: FichaConvocatoria, texto: str
) -> Parte:
    parte = resolver_inscripcion(s.inscripcion, ficha.convocatoria_id, conversacion.perfil)
    if parte is not None and parte.estado == "aclaracion_requerida":
        conversacion.preguntar("perfil", ["inscripcion"])
    return parte or Parte("informacion_insuficiente", NO_ENTENDIDO)


def responder_docentes(
    s: ServiciosChat, conversacion: Conversacion, ficha: FichaConvocatoria, texto: str
) -> Parte:
    """Si el mensaje nombra a un docente, dice qué dicta; si no, la lista completa."""
    nombrados = detectar_docentes(texto, ficha)
    if nombrados:
        return describir_docentes_nombrados(ficha, nombrados)
    return no_disponible(ficha, "docentes") or describir_docentes(ficha)


def responder_descuentos(
    s: ServiciosChat, conversacion: Conversacion, ficha: FichaConvocatoria, texto: str
) -> Parte:
    """Los del perfil de la persona si lo dijo («soy egresado, ¿hay descuento?»)."""
    return no_disponible(ficha, "pago_inicial") or describir_descuentos(ficha, conversacion.perfil)


def responder_publico(
    s: ServiciosChat, conversacion: Conversacion, ficha: FichaConvocatoria, texto: str
) -> Parte:
    return describir_publico(ficha, s.inscripcion.listar_perfiles())


def responder_programas(
    s: ServiciosChat, conversacion: Conversacion, ficha: FichaConvocatoria, texto: str
) -> Parte:
    return describir_programas(s.oferta.listar_vigentes())


def responder_contenido(
    s: ServiciosChat, conversacion: Conversacion, ficha: FichaConvocatoria, texto: str
) -> Parte:
    """«contenido» y cualquier consulta que no se reconoció: búsqueda en las fichas.

    Si Ollama no responde o la fila de generación está llena, el resto del mensaje
    se responde igual («¿cuánto cuesta y veré malware?» da al menos la inversión)."""
    try:
        parte = resolver_consulta_academica(
            s.academico,
            s.generador,
            ficha.convocatoria_id,
            None,
            texto,
            buscador=s.buscador,
            umbral_similitud=s.umbral_similitud,
            maximo_fichas=s.maximo_fichas,
        )
    except (BusquedaNoDisponible, GeneracionNoDisponible) as error:
        logger.warning("Consulta académica sin respuesta del modelo: %s", error)
        return Parte("informacion_insuficiente", CONTENIDOS_NO_DISPONIBLES)
    return parte or Parte("informacion_insuficiente", NO_ENTENDIDO)


RESPUESTAS_POR_TEMA: dict[str, RespuestaTema] = {
    "informacion_general": desde_ficha(describir_general, "informacion_general"),
    "fechas": desde_ficha(describir_fechas, "fechas"),
    "modalidad": desde_ficha(describir_modalidad, "modalidad"),
    "inversion": desde_ficha(describir_inversion, "pago_inicial"),
    "medios_pago": desde_ficha(describir_medios_pago, "pago_inicial"),
    "docentes": responder_docentes,
    "malla": desde_ficha(describir_malla, "malla"),
    "publico_objetivo": responder_publico,
    "programas": responder_programas,
    "requisitos": por_confirmar(REQUISITOS_POR_CONFIRMAR),
    "descuentos": responder_descuentos,
    "inscripcion": responder_inscripcion,
    "contenido": responder_contenido,
    "atencion_humana": lambda s, conversacion, ficha, texto: Parte(
        "derivada", "", derivacion=Derivacion("atencion_humana", "general")
    ),
    "registrar_interes": lambda s, conversacion, ficha, texto: registrar_interes(
        s.interesados, conversacion, ficha.convocatoria_id,
        "futura" if INTERES_FUTURO.search(sin_tildes(texto)) else "actual",
    ),
}


def responder_tema(
    s: ServiciosChat,
    conversacion: Conversacion,
    ficha: FichaConvocatoria,
    tema: str,
    texto: str,
) -> Parte:
    respuesta = RESPUESTAS_POR_TEMA.get(tema, responder_contenido)
    return respuesta(s, conversacion, ficha, texto)


# --- Flujo de la conversación --------------------------------------------------------


def responder(
    s: ServiciosChat, conversacion: Conversacion, texto: str, mensaje_id: int | None = None
) -> tuple[list[Parte], list[str], str | None]:
    """Decide la respuesta. Devuelve las partes, los temas atendidos y el saludo.
    `mensaje_id` es el mensaje entrante: una consulta derivada lo guarda como origen."""
    partes, temas, saludo = decidir(s, conversacion, texto)
    partes = aplicar_derivaciones(s.interesados, conversacion, partes, texto, mensaje_id, temas)
    return partes, temas, saludo


def decidir(
    s: ServiciosChat, conversacion: Conversacion, texto: str
) -> tuple[list[Parte], list[str], str | None]:
    vigentes = s.oferta.listar_vigentes()
    temas: list[str] = []
    consulta = texto
    numero = numero_de_opcion(texto)
    respondio_pregunta = False

    # 1. ¿Responde a una pregunta que hizo el chatbot?
    if conversacion.pendiente == "datos_contacto":
        intenciones, _ = conversacion.resolver_pendiente()
        partes = responder_datos_contacto(
            s.interesados, conversacion, texto, intenciones[0] if intenciones else "derivacion"
        )
        if partes is not None:
            return partes, ["datos_contacto"], None
        # No eran datos de contacto: se atiende como un mensaje nuevo.

    if conversacion.pendiente == "convocatoria":
        temas_previos, texto_previo = conversacion.resolver_pendiente()
        if numero is not None and 1 <= numero <= len(vigentes):
            elegida: ConvocatoriaVigente | None = vigentes[numero - 1]
        else:
            nombradas = detectar_programas(texto, vigentes)
            elegida = nombradas[0] if len(nombradas) == 1 else None
        if elegida is not None:
            respondio_pregunta = True
            conversacion.convocatoria_id = elegida.id
            # Si eligió el programa después de solo saludar, se le presenta el programa.
            temas = temas_previos or ["informacion_general"]
            if numero is not None and texto_previo:
                consulta = texto_previo

    elif conversacion.pendiente == "perfil":
        temas_previos, _ = conversacion.resolver_pendiente()
        perfil = elegir_perfil(texto, s.inscripcion.listar_perfiles())
        if perfil is not None:
            respondio_pregunta = True
            conversacion.perfil = perfil
            temas = temas_previos

    # Un número suelto sin una lista abierta no es una consulta: antes se
    # clasificaba por embeddings y terminaba como despedida.
    if numero is not None and not respondio_pregunta:
        return [Parte("informacion_insuficiente", NUMERO_SIN_OPCIONES)], [], None

    # 2. Lo que el mensaje dice por sí solo: perfil y programa.
    perfil_mencionado = detectar_perfil(texto)
    if perfil_mencionado:
        conversacion.perfil = perfil_mencionado

    nombradas = detectar_programas(texto, vigentes)
    cambio_de_programa = False
    if len(nombradas) == 1 and nombradas[0].id != conversacion.convocatoria_id:
        cambio_de_programa = conversacion.convocatoria_id is not None
        conversacion.convocatoria_id = nombradas[0].id

    # 3. De qué habla.
    if not temas:
        temas = detectar_temas(s.clasificador, consulta, s.umbral_tema)
    saludo = "¡Hola!" if "saludo" in temas else None
    temas = [t for t in temas if t != "saludo"]
    if not temas and nombradas:
        temas = ["informacion_general"]  # «info del diplomado de ciberseguridad»

    # Quien dice su perfil sin pedir otro dato concreto («quiero titularme con el
    # diplomado», «soy alumni») busca cómo inscribirse con ese perfil. Un tema que
    # solo detectaron los embeddings no basta para descartarlo.
    if perfil_mencionado and not respondio_pregunta and not pide_dato_concreto(consulta):
        temas = ["inscripcion"]

    # 4. Sin convocatoria elegida: se elige sola si hay una, o se pregunta.
    vigente_actual = next((v for v in vigentes if v.id == conversacion.convocatoria_id), None)
    if conversacion.convocatoria_id is not None and vigente_actual is None:
        conversacion.convocatoria_id = None  # dejó de estar vigente
    if conversacion.convocatoria_id is None:
        opciones = nombradas if len(nombradas) > 1 else vigentes
        if not vigentes:
            return [Parte("informacion_insuficiente", SIN_CONVOCATORIAS)], temas, saludo
        if len(opciones) == 1:
            conversacion.convocatoria_id = opciones[0].id
        else:
            conversacion.preguntar("convocatoria", temas, consulta)
            pregunta = f"¿Sobre qué programa quieres información?\n{menu_convocatorias(opciones)}"
            return [Parte("aclaracion_requerida", pregunta)], temas, saludo

    ficha = s.oferta.buscar_ficha(conversacion.convocatoria_id)
    if ficha is None:
        return [Parte("informacion_insuficiente", NO_ENTENDIDO)], temas, saludo

    # 5. Saludos y despedidas sin otra consulta.
    if not temas and saludo:
        texto_saludo = (
            f"Actualmente tenemos abierta la inscripción del {titulo(ficha)}. {CAPACIDADES}"
            if len(vigentes) == 1
            else f"Te ayudo con el {titulo(ficha)}. {CAPACIDADES}"
        )
        bienvenida = Parte("respondida", f"{texto_saludo}\n\n¿En qué puedo ayudarte?", con_cierre=False)
        return [bienvenida], ["saludo"], saludo

    if temas == ["despedida"]:
        despedida = Parte(
            "respondida",
            "¡Gracias por escribirnos! Si más adelante tienes otra consulta, aquí estaré.",
            con_cierre=False,
        )
        return [despedida], temas, None
    temas = [t for t in temas if t != "despedida"]

    # 6. Sin tema reconocido: si nombra a un docente, qué dicta; si no, se busca
    # en los contenidos de los módulos.
    if not temas:
        temas = ["docentes"] if detectar_docentes(consulta, ficha) else ["contenido"]

    partes = [responder_tema(s, conversacion, ficha, tema, consulta) for tema in temas]
    if cambio_de_programa:
        primera = partes[0]
        partes[0] = Parte(
            primera.estado, f"Ahora te ayudo con el {titulo(ficha)}. {primera.texto}", primera.con_cierre
        )
    return partes, temas, saludo


# --- Casos de uso ----------------------------------------------------------------------


def atender_mensaje(
    s: ServiciosChat, canal: str, identificador: str, texto: str
) -> RespuestaChat:
    inicio = perf_counter()
    texto = " ".join(texto.split())
    # Un mensaje por conversación a la vez y en orden; conversaciones distintas en
    # paralelo. La conversación se lee DENTRO del turno, así el segundo mensaje ve
    # lo que guardó el primero (por ejemplo, el programa que eligió).
    with s.turnos.turno(f"{canal}:{identificador}"):
        conversacion = s.registro.abrir(canal, identificador)
        entrante_id = s.registro.guardar_mensaje(conversacion.id, "entrante", texto)

        partes, temas, saludo = responder(s, conversacion, texto, entrante_id)
        respuesta = presentar_partes(partes, saludo)

        s.registro.actualizar(conversacion)
        # Incluye la espera del turno: es el tiempo que percibe quien escribe.
        duracion_ms = round((perf_counter() - inicio) * 1000)
        mensaje_id = s.registro.guardar_mensaje(
            conversacion.id,
            "saliente",
            respuesta.respuesta,
            convocatoria_id=conversacion.convocatoria_id,
            temas=temas,
            estado_respuesta=respuesta.estado,
            duracion_ms=duracion_ms,
        )
    logger.info("Mensaje atendido: temas=%s | %s ms", temas, duracion_ms)
    return RespuestaChat(mensaje_id, respuesta.estado, respuesta.respuesta, temas)


def valorar_respuesta(
    registro: RegistroConversaciones,
    canal: str,
    identificador: str,
    mensaje_id: int,
    valoracion: Literal["correcta", "incorrecta"],
    comentario: str | None,
) -> bool:
    """Guarda la valoración de una respuesta del chatbot en la conversación de esa
    sesión. Devuelve False si el mensaje no pertenece a esa conversación."""
    comentario = (comentario or "").strip() or None
    return registro.valorar(canal, identificador, mensaje_id, valoracion, comentario)
