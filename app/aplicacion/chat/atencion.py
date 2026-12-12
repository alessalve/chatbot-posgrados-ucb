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
from app.aplicacion.chat.temas import INTERES_FUTURO, SALUDO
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
    mencion_clara,
    numero_de_opcion,
    perfil_consultado,
    pide_contado,
    pide_dato_concreto,
    quitar_mencion,
    solo_nombra_programa,
    tiene_consulta,
)
from app.aplicacion.consultas.academica import resolver_consulta_academica
from app.aplicacion.consultas.contacto import contacto_academico, describir_contacto, sin_informacion
from app.aplicacion.consultas.ficha import (
    describir_cierre_inscripciones,
    describir_horario,
    describir_docentes,
    describir_duracion_tema,
    describir_docentes_nombrados,
    describir_fechas,
    describir_general,
    describir_inversion,
    describir_malla,
    describir_materiales,
    describir_medios_pago,
    describir_modalidad,
    describir_descuentos,
    describir_objetivo,
    describir_perfil_egreso,
    describir_programas,
    describir_publico,
    describir_ubicacion,
    menu_programas,
    no_disponible,
    tema_no_disponible,
    titulo,
)
from app.aplicacion.consultas.inscripcion import (
    describir_titulacion,
    resolver_inscripcion,
    resolver_requisitos,
)
from app.aplicacion.modelos import Adjunto, ConvocatoriaVigente, FichaConvocatoria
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
from app.dominio.oferta import tema_permitido

logger = logging.getLogger(__name__)

CAPACIDADES = (
    "Puedo ayudarte con información general, objetivo y perfil de egreso, a quién está "
    "dirigido, fechas, modalidad, inversión y formas de pago, requisitos y pasos de "
    "inscripción, docentes y contenido académico. "
    "Si necesitas hablar con una persona, te paso el contacto de quien atiende las "
    "consultas del programa."
)
NO_ENTENDIDO = f"No estoy seguro de haber entendido tu consulta. {CAPACIDADES}"
NUMERO_SIN_OPCIONES = f"No tengo opciones pendientes para elegir con un número. {CAPACIDADES}"
SIN_CONVOCATORIAS = "En este momento no tenemos programas publicados."
CONTENIDOS_NO_DISPONIBLES = (
    "En este momento no puedo revisar el contenido académico porque hay muchas "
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
    adjuntos: tuple[Adjunto, ...] = ()


def menu_convocatorias(convocatorias: list[ConvocatoriaVigente]) -> str:
    return menu_programas(convocatorias)


def preguntar_programa(
    opciones: list[ConvocatoriaVigente], bienvenida: bool, temas: list[str] | None = None
) -> str:
    """Al saludar sin elegir programa, se presenta la oferta y lo que el chat puede
    responder; en otros casos, solo se pregunta (decisión del 08/12/2026)."""
    if temas and "atencion_humana" in temas:
        # El contacto depende del programa: se dice para qué se pregunta.
        return (
            "¿Sobre qué programa es tu consulta? Así te paso el contacto de quien lo atiende.\n"
            f"{menu_convocatorias(opciones)}"
        )
    lista = f"Estos son nuestros programas de posgrado:\n{menu_convocatorias(opciones)}\n\n"
    if bienvenida:
        lista += f"{CAPACIDADES}\n\n"
    return f"{lista}¿Sobre cuál quieres información? Escribe su número o su nombre."


def recomendar_atencion_humana(s: "ServiciosChat", conversacion: Conversacion) -> Parte:
    """Pasado el límite de mensajes: se recomienda hablar con una persona, sin decir
    que hay un límite (decisión del 08/12/2026)."""
    ficha = (
        s.oferta.buscar_ficha(conversacion.convocatoria_id)
        if conversacion.convocatoria_id is not None
        else None
    )
    contacto = ficha.contacto if ficha is not None else s.oferta.contacto_general()
    return Parte(
        "derivada",
        "Para seguir resolviendo tus dudas, te recomiendo hablar directamente con "
        f"{describir_contacto(contacto)}, que puede atenderte personalmente.",
        con_cierre=False,
    )


def perfil_activo(s: "ServiciosChat", perfil: str | None) -> str | None:
    """El perfil reconocido en un mensaje, solo si sigue activo: uno desactivado en el
    panel ya no se ofrece ni se guarda en la conversación (etapa 5 del panel)."""
    return perfil if perfil is not None and perfil in s.inscripcion.perfiles_activos() else None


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


def responder_inscripcion(
    s: ServiciosChat, conversacion: Conversacion, ficha: FichaConvocatoria, texto: str
) -> Parte:
    parte = resolver_inscripcion(s.inscripcion, ficha.convocatoria_id, conversacion.perfil)
    if parte is not None and parte.estado == "aclaracion_requerida":
        conversacion.preguntar("perfil", ["inscripcion"])
    return parte or Parte("informacion_insuficiente", NO_ENTENDIDO)


def responder_requisitos(
    s: ServiciosChat, conversacion: Conversacion, ficha: FichaConvocatoria, texto: str
) -> Parte:
    """Los requisitos son institucionales: los mismos para cualquier programa."""
    parte = no_disponible(ficha, "requisitos") or resolver_requisitos(
        s.inscripcion, ficha.convocatoria_id
    )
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
    """Se responde con el descuento por el que se pregunta (decisión del 09/12/2026):
    «¿hay descuento por pronto pago?» → el del pago al contado; «¿hay descuento para
    administrativos?» → el de ese perfil; si no nombra ninguno, el perfil de la persona
    («soy egresado, ¿hay descuento?») o todos."""
    if pide_contado(texto):
        return no_disponible(ficha, "pago_inicial") or describir_descuentos(ficha, None, solo_contado=True)
    perfil = perfil_activo(s, perfil_consultado(texto)) or conversacion.perfil
    return no_disponible(ficha, "pago_inicial") or describir_descuentos(ficha, perfil)


def responder_publico(
    s: ServiciosChat, conversacion: Conversacion, ficha: FichaConvocatoria, texto: str
) -> Parte:
    return describir_publico(ficha, s.inscripcion.listar_perfiles(ficha.convocatoria_id))


def responder_programas(
    s: ServiciosChat, conversacion: Conversacion, ficha: FichaConvocatoria, texto: str
) -> Parte:
    return describir_programas(s.oferta.listar_vigentes())


def responder_contenido(
    s: ServiciosChat, conversacion: Conversacion, ficha: FichaConvocatoria, texto: str
) -> Parte:
    """«contenido» y cualquier consulta que no se reconoció: búsqueda en las
    descripciones de los módulos del programa elegido.

    Toda respuesta de este tipo termina con el contacto académico del programa
    (decisión del 09/12/2026): si hay respuesta, para profundizar; si la búsqueda no
    encuentra nada, se dice que está fuera del alcance del chat (decisión del
    08/12/2026), sin explicar qué dato falta ni registrar una derivación.

    Si Ollama no responde o la fila de generación está llena, el resto del mensaje
    se responde igual («¿cuánto cuesta y veré malware?» da al menos la inversión)."""
    try:
        parte = resolver_consulta_academica(
            s.academico,
            s.generador,
            ficha.convocatoria_id,
            None,
            SALUDO.sub("", texto, count=1),  # «Hola, ¿se ve malware?» → «¿se ve malware?»
            buscador=s.buscador,
            umbral_similitud=s.umbral_similitud,
            maximo_fichas=s.maximo_fichas,
        )
    except (BusquedaNoDisponible, GeneracionNoDisponible) as error:
        logger.warning("Consulta académica sin respuesta del modelo: %s", error)
        return Parte(
            "informacion_insuficiente",
            f"{CONTENIDOS_NO_DISPONIBLES} {contacto_academico(ficha.contacto)}",
        )
    if parte is None or parte.estado == "informacion_insuficiente":
        return sin_informacion(ficha.contacto)
    if parte.estado != "respondida":
        return parte  # el programa no admite consultas en su estado
    return Parte(parte.estado, f"{parte.texto}\n\n{contacto_academico(ficha.contacto)}", parte.con_cierre)


def responder_atencion_humana(
    s: ServiciosChat, conversacion: Conversacion, ficha: FichaConvocatoria, texto: str
) -> Parte:
    """Se entrega el contacto de quien atiende el programa. Si la persona deja sus
    datos, queda en la lista de interesados del panel; no se promete que alguien
    escribirá."""
    return Parte(
        "derivada",
        f"Puedes comunicarte con {describir_contacto(ficha.contacto)}, que puede atenderte personalmente.",
        derivacion=Derivacion("atencion_humana"),
    )


def responder_titulacion(
    s: ServiciosChat, conversacion: Conversacion, ficha: FichaConvocatoria, texto: str
) -> Parte:
    """Trámite de titulación: la guía oficial y los contactos exclusivos."""
    return describir_titulacion(s.inscripcion.buscar_titulacion(), ficha.contacto)


RESPUESTAS_POR_TEMA: dict[str, RespuestaTema] = {
    "informacion_general": desde_ficha(describir_general, "informacion_general"),
    "fechas": desde_ficha(describir_fechas, "fechas"),
    "duracion": desde_ficha(describir_duracion_tema, "duracion"),
    "modalidad": desde_ficha(describir_modalidad, "modalidad"),
    "inversion": desde_ficha(describir_inversion, "pago_inicial"),
    "medios_pago": desde_ficha(describir_medios_pago, "pago_inicial"),
    "docentes": responder_docentes,
    "malla": desde_ficha(describir_malla, "malla"),
    "material": desde_ficha(describir_materiales, "material"),
    "objetivo": desde_ficha(describir_objetivo, "objetivo"),
    "perfil_egreso": desde_ficha(describir_perfil_egreso, "perfil_egreso"),
    "publico_objetivo": responder_publico,
    "programas": responder_programas,
    "requisitos": responder_requisitos,
    "descuentos": responder_descuentos,
    "inscripcion": responder_inscripcion,
    "contenido": responder_contenido,
    "atencion_humana": responder_atencion_humana,
    "titulacion": responder_titulacion,
    "ubicacion": desde_ficha(describir_ubicacion, "modalidad"),
    "horario": desde_ficha(describir_horario, "modalidad"),
    "cierre_inscripciones": desde_ficha(describir_cierre_inscripciones, "inscripcion"),
    "certificado": lambda s, conversacion, ficha, texto: sin_informacion(ficha.contacto),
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
    # Un programa sin inscripciones abiertas solo da la información básica.
    if not tema_permitido(ficha.estado_oferta, tema):
        return tema_no_disponible(ficha)
    respuesta = RESPUESTAS_POR_TEMA.get(tema, responder_contenido)
    return respuesta(s, conversacion, ficha, texto)


# --- Flujo de la conversación --------------------------------------------------------


def responder(
    s: ServiciosChat, conversacion: Conversacion, texto: str
) -> tuple[list[Parte], list[str], str | None]:
    """Decide la respuesta. Devuelve las partes, los temas atendidos y el saludo."""
    partes, temas, saludo = decidir(s, conversacion, texto)
    partes = aplicar_derivaciones(conversacion, partes)
    return partes, temas, saludo


def decidir(
    s: ServiciosChat, conversacion: Conversacion, texto: str
) -> tuple[list[Parte], list[str], str | None]:
    # 0. Pasado el límite de mensajes del contexto, se recomienda la atención humana.
    #    Si el chatbot acababa de pedir los datos de contacto, se aceptan igual.
    if conversacion.alcanzo_limite() and conversacion.pendiente != "datos_contacto":
        return [recomendar_atencion_humana(s, conversacion)], ["limite_mensajes"], None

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
            if texto_previo and tiene_consulta(texto_previo):
                # Se retoma la pregunta hecha antes de elegir, aunque ningún tema la
                # reconociera («¿veremos Power BI?» → «3»: se busca en sus módulos).
                temas, consulta = temas_previos, texto_previo
            else:
                # Si eligió el programa después de solo saludar, se le presenta el programa.
                temas = temas_previos or ["informacion_general"]

    elif conversacion.pendiente == "perfil":
        temas_previos, _ = conversacion.resolver_pendiente()
        # La misma lista que se le mostró: depende del programa elegido.
        perfil = perfil_activo(s, elegir_perfil(texto, s.inscripcion.listar_perfiles(conversacion.convocatoria_id)))
        if perfil is not None:
            respondio_pregunta = True
            conversacion.perfil = perfil
            temas = temas_previos

    # Un número suelto sin una lista abierta no es una consulta: antes se
    # clasificaba por embeddings y terminaba como despedida.
    if numero is not None and not respondio_pregunta:
        return [Parte("informacion_insuficiente", NUMERO_SIN_OPCIONES)], [], None

    # 2. Lo que el mensaje dice por sí solo: perfil y programa.
    perfil_mencionado = perfil_activo(s, detectar_perfil(texto))
    if perfil_mencionado:
        conversacion.perfil = perfil_mencionado

    nombradas = detectar_programas(texto, vigentes)
    cambio_de_programa = False
    volver_a_elegir = False
    if len(nombradas) == 1 and nombradas[0].id != conversacion.convocatoria_id:
        if conversacion.convocatoria_id is not None and not mencion_clara(texto, nombradas[0]):
            # Con un programa ya elegido, una mención dudosa de otro («¿el diplomado
            # incluye base de datos?») no cambia de programa: se vuelve a mostrar la
            # oferta para que la persona elija (decisión del 08/12/2026).
            conversacion.convocatoria_id = None
            volver_a_elegir = True
        else:
            cambio_de_programa = conversacion.convocatoria_id is not None
            conversacion.convocatoria_id = nombradas[0].id

    # Sin la mención del programa, la pregunta llega limpia a los temas y al RAG
    # (decisión del 09/12/2026): «¿en el diplomado de robótica se programa PLC?» →
    # «¿se programa PLC?».
    limpia = quitar_mencion(consulta, nombradas)

    # 3. De qué habla.
    if not temas:
        temas = detectar_temas(s.clasificador, limpia, s.umbral_tema)
    # Quien responde a una pregunta del chatbot ya fue saludado.
    saludo = "¡Hola!" if "saludo" in temas and not respondio_pregunta else None
    temas = [t for t in temas if t != "saludo"]
    if nombradas and solo_nombra_programa(consulta, nombradas):
        temas = ["informacion_general"]  # «info del diplomado de ciberseguridad»
    # Si nombra el programa y pregunta otra cosa sin tema reconocido («¿en el
    # diplomado de ciberseguridad se estudia malware?»), se busca en los módulos (6.).

    # «¿Qué diplomados tienen?»: la oferta con el estado de cada programa, sin elegir
    # uno antes. La respuesta deja abierta la elección (número o nombre).
    if "programas" in temas and not nombradas:
        if not vigentes:
            return [Parte("informacion_insuficiente", SIN_CONVOCATORIAS)], temas, saludo
        conversacion.preguntar("convocatoria", [])
        return [describir_programas(vigentes)], ["programas"], saludo

    # Quien dice su perfil sin pedir otro dato concreto («quiero titularme con el
    # diplomado», «soy alumni») busca cómo inscribirse con ese perfil. Un tema que
    # solo detectaron los embeddings no basta para descartarlo.
    if perfil_mencionado and not respondio_pregunta and not pide_dato_concreto(limpia):
        temas = ["inscripcion"]

    # 4. Sin convocatoria elegida: se elige sola si hay una, o se pregunta.
    vigente_actual = next((v for v in vigentes if v.id == conversacion.convocatoria_id), None)
    if conversacion.convocatoria_id is not None and vigente_actual is None:
        conversacion.convocatoria_id = None  # dejó de estar vigente
    if conversacion.convocatoria_id is None:
        opciones = nombradas if len(nombradas) > 1 and not volver_a_elegir else vigentes
        if not vigentes:
            return [Parte("informacion_insuficiente", SIN_CONVOCATORIAS)], temas, saludo
        if len(opciones) == 1:
            conversacion.convocatoria_id = opciones[0].id
        else:
            conversacion.preguntar("convocatoria", temas, limpia)
            # Cualquier mensaje que no nombra un programa recibe la lista (decisión del
            # 08/12/2026); si no pregunta nada concreto, también lo que el chat responde.
            bienvenida = not temas and not tiene_consulta(limpia)
            pregunta = preguntar_programa(opciones, bienvenida=bienvenida, temas=temas)
            return [Parte("aclaracion_requerida", pregunta)], temas, saludo

    ficha = s.oferta.buscar_ficha(conversacion.convocatoria_id)
    if ficha is None:
        return [Parte("informacion_insuficiente", NO_ENTENDIDO)], temas, saludo

    # 5. Saludos y despedidas sin otra consulta. Un saludo con una pregunta que ningún
    #    tema reconoce («Hola, ¿vamos a hacer pentesting?») sigue al paso 6.
    if not temas and saludo and not tiene_consulta(limpia):
        texto_saludo = (
            f"Actualmente tenemos abierta la inscripción del programa {titulo(ficha)}. {CAPACIDADES}"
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
        temas = ["docentes"] if detectar_docentes(limpia, ficha) else ["contenido"]

    partes = []
    for tema in temas:
        parte = responder_tema(s, conversacion, ficha, tema, limpia)
        if all(parte.texto != anterior.texto for anterior in partes):
            partes.append(parte)
    if cambio_de_programa:
        primera = partes[0]
        partes[0] = Parte(
            primera.estado, f"Ahora te ayudo con el programa {titulo(ficha)}. {primera.texto}", primera.con_cierre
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
        s.registro.guardar_mensaje(conversacion.id, "entrante", texto)

        partes, temas, saludo = responder(s, conversacion, texto)
        respuesta = presentar_partes(partes, saludo)
        conversacion.contar_mensaje()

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
    return RespuestaChat(mensaje_id, respuesta.estado, respuesta.respuesta, temas, respuesta.adjuntos)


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
