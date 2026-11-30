"""Atención de consultas en lenguaje natural.

Recibe el texto de un mensaje, conserva el contexto de la conversación
(convocatoria y perfil elegidos), infiere de qué tema habla la persona y llama
a los casos de uso que ya existen. El interesado nunca elige un «tema»: el
chatbot lo detecta.
"""

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from time import perf_counter
from typing import Literal, Protocol

from app.consultas import (
    BuscadorModulos,
    CatalogoAcademico,
    CatalogoInscripcion,
    EstadoOferta,
    GeneradorAcademico,
    Parte,
    PerfilPostulante,
    RespuestaConsulta,
    presentar_partes,
    resolver_consulta_academica,
    resolver_inscripcion,
)
from app.informacion import (
    FichaConvocatoria,
    describir_docentes,
    describir_fechas,
    describir_general,
    describir_inversion,
    describir_malla,
    describir_medios_pago,
    describir_modalidad,
    no_disponible,
    titulo,
)

logger = logging.getLogger("uvicorn.error")

MAXIMO_TEMAS_POR_MENSAJE = 2

# Frases de ejemplo de cada tema. El clasificador compara el mensaje con ellas
# usando embeddings. Para agregar un tema o mejorar la detección, se agregan
# ejemplos aquí y se vuelve a medir con evaluacion/evaluar_conversacion.py.
EJEMPLOS_TEMAS: dict[str, list[str]] = {
    "saludo": ["hola", "buen día", "buenas tardes", "buenas noches", "hola, buenos días"],
    "despedida": [
        "gracias",
        "muchas gracias",
        "eso es todo, gracias",
        "ok, gracias por la información",
        "listo, hasta luego",
    ],
    "informacion_general": [
        "quiero información sobre el diplomado",
        "me puede dar información del programa",
        "más información por favor",
        "de qué trata el diplomado",
        "me interesa el diplomado",
    ],
    "fechas": [
        "cuándo empieza",
        "cuál es la fecha de inicio",
        "cuándo comienzan las clases",
        "cuándo termina el diplomado",
        "cuánto dura el diplomado",
    ],
    "modalidad": [
        "las clases son virtuales o presenciales",
        "cuál es la modalidad",
        "qué horario tienen las clases",
        "en qué días son las clases",
        "es en línea",
    ],
    "inversion": [
        "cuánto cuesta",
        "cuál es el precio del diplomado",
        "cuánto es la inversión",
        "en cuántas cuotas puedo pagar",
        "cuánto es la cuota inicial",
    ],
    "medios_pago": [
        "cómo puedo pagar",
        "a qué cuenta debo depositar",
        "cuál es el número de cuenta",
        "puedo pagar con QR",
        "datos para hacer la transferencia",
    ],
    "inscripcion": [
        "cómo me inscribo",
        "dónde me inscribo",
        "quiero inscribirme",
        "cuál es el proceso de inscripción",
        "me pasa el enlace de inscripción",
    ],
    "requisitos": [
        "qué documentos necesito",
        "cuáles son los requisitos",
        "qué debo presentar para inscribirme",
        "necesito mi título",
    ],
    "descuentos": [
        "hay descuentos",
        "tienen descuento para egresados",
        "hay convenios con empresas",
        "hay descuento corporativo",
    ],
    "docentes": [
        "quiénes son los docentes",
        "quién dicta las clases",
        "qué profesores tiene el diplomado",
        "quién enseña el módulo",
    ],
    "malla": [
        "cuáles son los módulos",
        "qué materias tiene el diplomado",
        "cuál es el plan de estudios",
        "qué contenido tiene el programa",
    ],
    "contenido": [
        "voy a aprender a proteger aplicaciones",
        "veremos pruebas de penetración",
        "se enseña desarrollo seguro",
        "aprenderé sobre malware",
        "el diplomado incluye seguridad en la nube",
    ],
}

CAPACIDADES = (
    "Puedo ayudarte con información general, fechas, modalidad, inversión y formas "
    "de pago, pasos de inscripción, docentes y contenidos de los módulos."
)
NO_ENTENDIDO = f"No estoy seguro de haber entendido tu consulta. {CAPACIDADES}"
SIN_CONVOCATORIAS = "En este momento no hay programas con inscripciones abiertas."
REQUISITOS_POR_CONFIRMAR = (
    "La lista de documentos requeridos para esta versión está por confirmar."
)
DESCUENTOS_POR_CONFIRMAR = (
    "Las condiciones de descuento para esta versión están por confirmar."
)


# --- Puertos ---------------------------------------------------------------------


@dataclass
class EstadoConversacion:
    id: int
    convocatoria_id: int | None = None
    perfil: str | None = None
    pendiente: Literal["convocatoria", "perfil"] | None = None
    temas_pendientes: list[str] = field(default_factory=list)
    texto_pendiente: str | None = None


@dataclass(frozen=True)
class ConvocatoriaVigente:
    id: int
    programa: str
    numero_version: int
    estado_oferta: EstadoOferta


class RegistroConversaciones(Protocol):
    def abrir(self, canal: str, identificador: str) -> EstadoConversacion: ...

    def actualizar(self, conversacion: EstadoConversacion) -> None: ...

    def guardar_mensaje(
        self,
        conversacion_id: int,
        direccion: Literal["entrante", "saliente"],
        texto: str,
        *,
        convocatoria_id: int | None = None,
        temas: list[str] | None = None,
        estado_respuesta: str | None = None,
        duracion_ms: int | None = None,
    ) -> int: ...


class CatalogoConversacion(CatalogoInscripcion, CatalogoAcademico, Protocol):
    def listar_vigentes(self) -> list[ConvocatoriaVigente]: ...

    def listar_perfiles(self) -> list[PerfilPostulante]: ...

    def buscar_ficha(self, convocatoria_id: int) -> FichaConvocatoria | None: ...


class ClasificadorTemas(Protocol):
    def puntuar(self, texto: str) -> dict[str, float]:
        """Similitud del texto con cada tema (la mayor entre sus ejemplos)."""
        ...


@dataclass(frozen=True)
class ServiciosChat:
    """Lo que necesita la atención de mensajes; se arma en app/main.py."""

    registro: RegistroConversaciones
    catalogo: CatalogoConversacion
    clasificador: ClasificadorTemas
    buscador: BuscadorModulos
    generador: GeneradorAcademico
    umbral_tema: float
    umbral_similitud: float
    maximo_fichas: int


@dataclass(frozen=True)
class RespuestaChat:
    mensaje_id: int
    estado: str
    respuesta: str
    temas: list[str]


# --- Interpretación del texto ----------------------------------------------------


def sin_tildes(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFD", texto.casefold())
    return "".join(c for c in descompuesto if unicodedata.category(c) != "Mn")


def palabras(texto: str) -> list[str]:
    return re.findall(r"\w+", sin_tildes(texto))


OPCION_NUMERICA = re.compile(r"^\s*(?:la\s+)?(?:opci[oó]n\s*)?(\d{1,2})\s*[.)]?\s*$", re.I)


def numero_de_opcion(texto: str) -> int | None:
    coincidencia = OPCION_NUMERICA.match(texto)
    return int(coincidencia.group(1)) if coincidencia else None


# Separa «¿cuánto cuesta y cuándo empieza?» en dos consultas. Solo corta en « y »
# si lo sigue una palabra interrogativa, para no partir «desarrollo y operaciones».
SEPARADOR = re.compile(
    r"[?¿!.;\n]+|\s+y\s+(?=(?:cu[aá]n\w*|c[oó]mo|qu[eé]|d[oó]nde|qui[eé]n\w*|hay|tienen|me)\b)",
    re.I,
)


def segmentos(texto: str) -> list[str]:
    partes = [s.strip(" ,") for s in SEPARADOR.split(texto) if s and s.strip(" ,")]
    return [s for s in partes if re.search(r"\w", s)]


def detectar_temas(clasificador: ClasificadorTemas, texto: str, umbral: float) -> list[str]:
    """Hasta dos temas, en el orden en que aparecen en el mensaje."""

    def mejor(fragmento: str) -> str | None:
        puntajes = clasificador.puntuar(fragmento)
        if not puntajes:
            return None
        tema, puntaje = max(puntajes.items(), key=lambda par: par[1])
        return tema if puntaje >= umbral else None

    temas: list[str] = []
    fragmentos = segmentos(texto)
    if len(fragmentos) > 1:
        for fragmento in fragmentos:
            tema = mejor(fragmento)
            if tema and tema not in temas:
                temas.append(tema)

    # Con un solo fragmento, o si ninguno se reconoció, se clasifica el mensaje entero.
    if not temas:
        tema = mejor(texto)
        if tema:
            temas.append(tema)

    # El saludo no cuenta como consulta si viene acompañado de otro tema.
    if len(temas) > 1 and "saludo" in temas:
        temas.remove("saludo")
        temas.insert(0, "saludo")
        return temas[: MAXIMO_TEMAS_POR_MENSAJE + 1]
    return temas[:MAXIMO_TEMAS_POR_MENSAJE]


PALABRAS_GENERICAS = {
    "diplomado", "maestria", "especialidad", "doctorado", "programa",
    "en", "de", "del", "la", "el", "los", "las", "y", "para", "con", "a",
}
TIPOS_DE_PROGRAMA = {"diplomado", "maestria", "especialidad", "doctorado", "programa"}


def detectar_programas(texto: str, vigentes: list[ConvocatoriaVigente]) -> list[ConvocatoriaVigente]:
    """Programas que el mensaje nombra. Se exigen dos palabras distintivas del nombre,
    o una si el mensaje también dice «diplomado», «maestría», etc. Así «desarrollo
    seguro» no se confunde con «Ciberseguridad de Desarrollo y Operaciones»."""
    del_mensaje = set(palabras(texto))
    menciona_tipo = bool(del_mensaje & TIPOS_DE_PROGRAMA)

    puntajes = []
    for convocatoria in vigentes:
        distintivas = set(palabras(convocatoria.programa)) - PALABRAS_GENERICAS
        aciertos = len(distintivas & del_mensaje)
        if aciertos >= 2 or (aciertos == 1 and menciona_tipo):
            puntajes.append((aciertos, convocatoria))

    if not puntajes:
        return []
    maximo = max(p for p, _ in puntajes)
    return [c for p, c in puntajes if p == maximo]


# El orden importa: «egresado de otra universidad» es externo, no alumni.
PATRONES_PERFIL = [
    ("externo", r"\b(otra universidad|no soy (egresad[oa] )?de la ucb|extern[oa])\b"),
    ("titulacion_diplomado", r"\b(titularme|titularse|titular|titulacion|titulo por diplomado)\b"),
    ("alumni", r"\b(egresad[oa]s?|alumni|exalumn[oa]|ex alumn[oa])\b"),
    ("corporativo", r"\b(corporativ[oa]|somos (un grupo|varios)|de (mi|nuestra) empresa)\b"),
]


def detectar_perfil(texto: str) -> str | None:
    normalizado = sin_tildes(texto)
    for perfil, patron in PATRONES_PERFIL:
        if re.search(patron, normalizado):
            return perfil
    return None


def elegir_perfil(texto: str, perfiles: list[PerfilPostulante]) -> str | None:
    numero = numero_de_opcion(texto)
    if numero is not None:
        return perfiles[numero - 1].codigo if 1 <= numero <= len(perfiles) else None
    normalizado = sin_tildes(texto)
    for perfil in perfiles:
        if sin_tildes(perfil.nombre) in normalizado:
            return perfil.codigo
    return detectar_perfil(texto)


def menu_convocatorias(convocatorias: list[ConvocatoriaVigente]) -> str:
    return "\n".join(
        f"{i}. {c.programa} ({c.numero_version}.ª versión)"
        for i, c in enumerate(convocatorias, 1)
    )


# --- Respuesta por tema ----------------------------------------------------------


def responder_tema(
    s: ServiciosChat,
    conversacion: EstadoConversacion,
    ficha: FichaConvocatoria,
    tema: str,
    texto: str,
) -> Parte:
    descripciones = {
        "informacion_general": describir_general,
        "fechas": describir_fechas,
        "modalidad": describir_modalidad,
        "inversion": describir_inversion,
        "medios_pago": describir_medios_pago,
        "docentes": describir_docentes,
        "malla": describir_malla,
    }
    if tema in descripciones:
        tema_estado = "pago_inicial" if tema in ("inversion", "medios_pago") else tema
        return no_disponible(ficha, tema_estado) or descripciones[tema](ficha)

    if tema == "requisitos":
        return Parte("informacion_insuficiente", REQUISITOS_POR_CONFIRMAR)

    if tema == "descuentos":
        return Parte("informacion_insuficiente", DESCUENTOS_POR_CONFIRMAR)

    if tema == "inscripcion":
        parte = resolver_inscripcion(s.catalogo, ficha.convocatoria_id, conversacion.perfil)
        if parte is not None and parte.estado == "aclaracion_requerida":
            conversacion.pendiente = "perfil"
            conversacion.temas_pendientes = ["inscripcion"]
        return parte or Parte("informacion_insuficiente", NO_ENTENDIDO)

    # «contenido» y cualquier consulta que no se reconoció: búsqueda en las fichas.
    parte = resolver_consulta_academica(
        s.catalogo,
        s.generador,
        ficha.convocatoria_id,
        None,
        texto,
        buscador=s.buscador,
        umbral_similitud=s.umbral_similitud,
        maximo_fichas=s.maximo_fichas,
    )
    return parte or Parte("informacion_insuficiente", NO_ENTENDIDO)


def limpiar_pendiente(conversacion: EstadoConversacion) -> None:
    conversacion.pendiente = None
    conversacion.temas_pendientes = []
    conversacion.texto_pendiente = None


def responder(
    s: ServiciosChat, conversacion: EstadoConversacion, texto: str
) -> tuple[list[Parte], list[str], str | None]:
    """Decide la respuesta. Devuelve las partes, los temas atendidos y el saludo."""
    vigentes = s.catalogo.listar_vigentes()
    temas: list[str] = []
    consulta = texto

    # 1. ¿Responde a una pregunta que hizo el chatbot?
    if conversacion.pendiente == "convocatoria":
        numero = numero_de_opcion(texto)
        if numero is not None and 1 <= numero <= len(vigentes):
            elegida: ConvocatoriaVigente | None = vigentes[numero - 1]
        else:
            nombradas = detectar_programas(texto, vigentes)
            elegida = nombradas[0] if len(nombradas) == 1 else None
        if elegida is not None:
            conversacion.convocatoria_id = elegida.id
            temas = list(conversacion.temas_pendientes)
            if numero is not None and conversacion.texto_pendiente:
                consulta = conversacion.texto_pendiente
        limpiar_pendiente(conversacion)

    elif conversacion.pendiente == "perfil":
        perfil = elegir_perfil(texto, s.catalogo.listar_perfiles())
        if perfil is not None:
            conversacion.perfil = perfil
            temas = list(conversacion.temas_pendientes)
        limpiar_pendiente(conversacion)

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
            conversacion.pendiente = "convocatoria"
            conversacion.temas_pendientes = temas
            conversacion.texto_pendiente = consulta
            return (
                [Parte("aclaracion_requerida", f"¿Sobre qué programa quieres información?\n{menu_convocatorias(opciones)}")],
                temas,
                saludo,
            )

    ficha = s.catalogo.buscar_ficha(conversacion.convocatoria_id)
    if ficha is None:
        return [Parte("informacion_insuficiente", NO_ENTENDIDO)], temas, saludo

    # 5. Saludos y despedidas sin otra consulta.
    if not temas and saludo:
        texto_saludo = (
            f"Actualmente tenemos abierta la inscripción del {titulo(ficha)}. {CAPACIDADES}"
            if len(vigentes) == 1
            else f"Te ayudo con el {titulo(ficha)}. {CAPACIDADES}"
        )
        return (
            [Parte("respondida", f"{texto_saludo}\n\n¿En qué puedo ayudarte?", con_cierre=False)],
            ["saludo"],
            saludo,
        )

    if temas == ["despedida"]:
        return (
            [Parte("respondida", "¡Gracias por escribirnos! Si más adelante tienes otra consulta, aquí estaré.", con_cierre=False)],
            temas,
            None,
        )
    temas = [t for t in temas if t != "despedida"]

    # 6. Sin tema reconocido: se busca en los contenidos de los módulos.
    if not temas:
        temas = ["contenido"]

    partes = [responder_tema(s, conversacion, ficha, tema, consulta) for tema in temas]
    if cambio_de_programa:
        partes[0] = Parte(partes[0].estado, f"Ahora te ayudo con el {titulo(ficha)}. {partes[0].texto}", partes[0].con_cierre)
    return partes, temas, saludo


# --- Caso de uso -------------------------------------------------------------------


def atender_mensaje(
    s: ServiciosChat, canal: str, identificador: str, texto: str
) -> RespuestaChat:
    inicio = perf_counter()
    texto = " ".join(texto.split())
    conversacion = s.registro.abrir(canal, identificador)
    s.registro.guardar_mensaje(conversacion.id, "entrante", texto)

    partes, temas, saludo = responder(s, conversacion, texto)
    respuesta: RespuestaConsulta = presentar_partes(partes, saludo)

    s.registro.actualizar(conversacion)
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
