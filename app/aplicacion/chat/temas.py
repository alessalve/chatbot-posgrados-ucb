"""Temas que el chatbot reconoce: reglas por palabras clave y frases de ejemplo.

La detección es híbrida (ver interpretacion.detectar_temas):
1. PATRONES_TEMAS: expresiones que identifican un tema sin ambigüedad. Se revisan
   primero porque son exactas y explicables.
2. EJEMPLOS_TEMAS: si ninguna regla aplica, se compara el mensaje con estas frases
   usando embeddings, que reconocen paráfrasis («¿las clases son en vivo?»).
"""

import re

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
    ],
    "duracion": [
        "cuánto dura el programa",
        "cuánto tiempo es",
        "cuántos meses dura",
        "cuántas horas académicas tiene",
        "cuál es la duración",
    ],
    "modalidad": [
        "las clases son virtuales o presenciales",
        "cuál es la modalidad",
        "es en línea",
    ],
    "horario": [
        "qué horario tienen las clases",
        "en qué días son las clases",
        "a qué hora son las clases",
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
    "programas": [
        "qué diplomados tienen",
        "qué programas hay disponibles",
        "qué otros diplomados ofrecen",
        "hay maestrías",
    ],
    "publico_objetivo": [
        "a quién está dirigido el diplomado",
        "qué perfil debo tener",
        "para quién es el diplomado",
        "quiénes pueden inscribirse",
    ],
    "objetivo": [
        "cuál es el objetivo del diplomado",
        "para qué sirve el diplomado",
        "qué busca el programa",
        "cuáles son los objetivos",
    ],
    "perfil_egreso": [
        "cuál es el perfil de egreso",
        "qué podré hacer al terminar el diplomado",
        "qué competencias tendré al egresar",
        "qué perfil tiene el graduado",
    ],
    "ubicacion": [
        "dónde son las clases",
        "en qué lugar pasan clases",
        "cuál es la dirección",
    ],
    "certificado": [
        "entregan certificado",
        "qué título obtengo al terminar",
        "me dan un diploma",
    ],
    "cierre_inscripciones": [
        "hasta cuándo puedo inscribirme",
        "cuándo cierran las inscripciones",
        "cuál es la fecha límite para inscribirse",
    ],
    "titulacion": [
        "cómo es el trámite de titulación",
        "qué documentos necesito para titularme",
        "con quién hablo por la titulación",
        "cómo me titulo del diplomado",
    ],
    # Etapa 6: el brochure, el afiche o un documento informativo de la convocatoria.
    "material": [
        "me puedes enviar el brochure",
        "tienen algún folleto del diplomado",
        "me pasas el afiche del programa",
        "quiero el pdf con la información del diplomado",
        "tienen un tríptico del programa",
        "me pasas el catálogo del diplomado",
        "hay algún panfleto o volante",
        "quiero ver la propaganda del diplomado",
        "tienen material informativo",
    ],
    "contenido": [
        "voy a aprender a proteger aplicaciones",
        "veremos pruebas de penetración",
        "se enseña desarrollo seguro",
        "aprenderé sobre malware",
        "el diplomado incluye seguridad en la nube",
    ],
}

# Reglas por palabras clave, en orden de prioridad: si un fragmento coincide con
# varias, gana la primera. «¿Qué requisitos hay para inscribirse?» es requisitos,
# no inscripción; «gracias, ¿cuánto cuesta?» es inversión, no despedida.
# Se aplican al texto en minúsculas y sin tildes (sin_tildes).
PATRONES_TEMAS: dict[str, re.Pattern[str]] = {
    tema: re.compile(patron)
    for tema, patron in {
        # Pedidos de una persona y de aviso: primero, porque piden una acción, no un dato
        # («quiero hablar con alguien sobre el precio» no es una pregunta de inversión).
        "atencion_humana": r"\b(hablar|comunicarme|conversar|contactarme) con (una persona|alguien|"
        r"un asesor|una asesora|el coordinador|la coordinadora|un humano|una humana)\b"
        r"|\batencion (humana|personalizada)\b|\bquiero (un|una) (asesor|asesora|persona)\b",
        "registrar_interes": r"\b(avis(ar|e|en|arme|enme)|contact(en|enme))\b"
        r"|\bme (interesa|gustaria) (la )?(proxima|siguiente|nueva) (version|convocatoria)\b",
        "programas": r"\b(que|cuales|otros|mas) (diplomados|programas|maestrias|posgrados|cursos)\b"
        r"|\bcatalogos? de (diplomados|programas|maestrias|posgrados|cursos)\b"
        r"|\b(diplomados?|programas?|maestrias?|posgrados?) (hay|tienen|ofrecen|disponibles)\b",
        # Perfil de egreso antes que público objetivo: «¿qué perfil de egreso tiene?».
        "perfil_egreso": r"\b(perfil (de|del) (egres\w*|graduado|titulado)|que podre hacer|"
        r"al (terminar|egresar|concluir)|competencias)\b",
        # Público objetivo antes que objetivo: «¿cuál es el público objetivo?».
        "publico_objetivo": r"\b(publico objetivo|dirigido|para quien(es)? es|que perfil|"
        r"quien(es)? (puede|pueden) (inscribirse|postular|participar))\b",
        "objetivo": r"\b(objetivos?|proposito|para que sirve|que busca)\b",
        # Antes que requisitos e inscripción: «documentos para la titulación» es el
        # trámite de titulación (guía y contactos), no los requisitos de inscripción.
        # «¿Cómo me titulo?» es el trámite; «titularme con el diplomado» es el perfil de
        # inscripción y se descarta antes (interpretacion.VIA_DIPLOMADO).
        "titulacion": r"\b(tramites? de (titulacion|titulo)|guia de titulacion|"
        r"como (me )?titul\w*|me titulo|como (es|funciona|se hace|hago) (el tramite de |la |para )?titul\w*|"
        r"titulacion (del|de este|de mi|de la) \w+|(obtener|sacar|tramitar) (el |mi )?titulo|"
        r"(costos?|cuesta|requisitos|documentos|papeles)\b.{0,30}\b(titul(acion|arme|arse)|me titulo)|registros academicos|"
        r"(con quien|a quien) (hablo|me comunico|consulto|pregunto) (por|sobre|para) (la |mi )?titulacion)\b",
        # Antes que requisitos: «documento informativo» pide el material, no un requisito.
        # «Catálogo de programas» pide la oferta (tema programas), no un archivo.
        "material": r"\b(brochures?|brochur\w*|folletos?|afiches?|flyers?|documentos? informativos?|"
        r"tripticos?|dipticos?|panfletos?|volantes?|propagandas?|publicidad|"
        r"catalogos?(?! de (diplomados|programas|maestrias|posgrados|cursos))|"
        r"material (informativo|promocional|de difusion|del (programa|diplomado))|"
        r"(el|un|algun|ese) pdf)\b",
        "certificado": r"\b(certificad\w*|certificaci\w*|que (titulo|diploma) (me dan|obtengo|recibo|otorgan|"
        r"entregan)|(entregan|dan|otorgan) (un )?(diploma|titulo))\b",
        # Antes que fechas («hasta cuándo») e inscripción.
        "cierre_inscripciones": r"\b(hasta cuando (puedo|me puedo|se puede|hay)|"
        r"(cierran?|cierre de|terminan|acaban) (las )?inscripciones|fecha limite|"
        r"plazo (para|de) (la )?inscri\w*|ultimo dia (para|de) inscri\w*)\b",
        # Antes que modalidad: «¿dónde son las clases?» pregunta el lugar.
        "ubicacion": r"\b(donde (son|seran|es|sera|se dan|se pasan|pasan|se pasa|se realizan) (las )?clases|"
        r"donde (queda|estan|esta ubicad\w*)|direccion|ubicaci\w*|en que (lugar|sede|campus)|sede)\b",
        "requisitos": r"\b(requisitos?|documentos?|que necesito|papeles)\b",
        # «¿Y por pronto pago?»: el descuento del pago al contado, no las formas de pago.
        "descuentos": r"\b(descuentos?|convenios?|becas?|rebajas?|pronto pago|al contado)\b",
        "medios_pago": r"\b(numero de cuenta|cuenta bancaria|deposit\w*|transferencia\w*|qr|"
        r"(como|donde) (puedo )?pagar|formas? de pago|medios? de pago)\b",
        "inscripcion": r"\b(inscrib\w*|inscripci\w*|matricul\w*|postul\w*)\b",
        "inversion": r"\b(cuanto (cuesta|sale|vale)|costos?|precios?|inversion|cuotas?|"
        r"mensualidad\w*|pago inicial)\b",
        # Antes que fechas: «¿cuánto dura?» se responde aunque no haya fecha de inicio.
        "duracion": r"\b(cuanto (tiempo )?dura\w*|duracion|cuanto tiempo (es|son|toma|lleva|tarda|demora)|"
        r"cuantos (meses|semestres|anos)|cuantas horas|horas academicas|carga horaria)\b",
        "fechas": r"\b(cuando (empieza|inicia|comienza|termina|finaliza|acaba)|hasta cuando|"
        r"fechas?)\b",
        # Antes que modalidad: «¿en qué horario son las clases virtuales?» pide el horario.
        "horario": r"\b(horarios?|a que hora|que hora|en que dias|que dias (son|hay|se pasan|pasan))\b",
        "modalidad": r"\b(modalidad|virtual|presencial|semipresencial|en linea|online|en vivo)\b",
        # «Soy docente de la UCB» describe a la persona (perfil personal_ucb), no pregunta
        # por el plantel.
        "docentes": r"\b((?<!soy )(?<!somos )(?:docentes?|profesor\w*)"
        r"(?! (?:de|en) (?:la )?(?:ucb|universidad|catolica))\b|catedratic\w*|plantel|"
        r"quien(es)? (dicta|dictan|ensena|ensenan|da|dan)\b)",
        "malla": r"\b(modulos|malla|plan de estudios?|materias|asignaturas)\b",
        "despedida": r"\b(gracias|hasta luego|adios|chau|eso (es|era|seria) todo)\b",
        "informacion_general": r"\b(informacion|info|detalles|me interesa)\b",
    }.items()
}

# Temas que, en el mismo fragmento, absorben a otros que solo acompañan la pregunta:
# «¿cuánto cuesta la inscripción?» es inversión; «¿dónde pago la inscripción?», medios
# de pago. Pedir una persona o un aviso absorbe todo: es una acción, no un dato.
# Cualquier tema concreto absorbe además a «informacion_general» y a «despedida»
# («gracias, ¿cuánto cuesta?» es inversión).
ABSORBE: dict[str, frozenset[str]] = {
    "requisitos": frozenset({"inscripcion"}),
    "titulacion": frozenset({"requisitos", "inscripcion", "inversion"}),
    "certificado": frozenset({"requisitos"}),
    "cierre_inscripciones": frozenset({"inscripcion", "fechas"}),
    "ubicacion": frozenset({"modalidad", "horario"}),
    "modalidad": frozenset({"horario"}),
    # «¿Hay descuento para docentes?» pregunta por un descuento, no por el plantel.
    "descuentos": frozenset({"inversion", "inscripcion", "docentes"}),
    "inversion": frozenset({"inscripcion"}),
    "medios_pago": frozenset({"inscripcion", "inversion"}),
    "fechas": frozenset({"inscripcion"}),
    "duracion": frozenset({"inscripcion"}),
}
GENERALES = frozenset({"informacion_general", "despedida"})
ACCIONES = frozenset({"atencion_humana", "registrar_interes"})


def absorbe(tema: str) -> frozenset[str]:
    if tema in ACCIONES:
        return frozenset(PATRONES_TEMAS) - {tema}
    if tema in GENERALES:
        return frozenset()
    return ABSORBE.get(tema, frozenset()) | GENERALES


# El saludo se reconoce solo al inicio del mensaje y se separa del resto, para que
# «Hola, ¿qué modalidad es?» se clasifique como «qué modalidad es».
SALUDO = re.compile(
    r"^\s*(hola+|buen[oa]s?\s+(d[ií]as?|tardes|noches)|buen\s+d[ií]a|buenas|saludos|qu[eé]\s+tal)"
    r"\b[\s,.;:!¡]*",
    re.IGNORECASE,
)

# Saludo y despedida solo se aceptan por regla. Con embeddings, un texto corto sin
# relación («1», un apellido) se parece a «hola» o «gracias» más que a otro tema.
TEMAS_SOLO_POR_REGLA = frozenset({"saludo", "despedida", "atencion_humana", "registrar_interes"})

# Un interés en la versión siguiente, no en la que está abierta.
INTERES_FUTURO = re.compile(r"\b(proxima|siguiente|nueva|otra) (version|convocatoria)\b")
