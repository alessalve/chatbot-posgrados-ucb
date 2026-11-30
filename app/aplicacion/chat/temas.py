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
        r"|\b(diplomados?|programas?|maestrias?|posgrados?) (hay|tienen|ofrecen|disponibles)\b",
        "publico_objetivo": r"\b(dirigido|para quien(es)? es|que perfil|"
        r"quien(es)? (puede|pueden) (inscribirse|postular|participar))\b",
        "requisitos": r"\b(requisitos?|documentos?|que necesito|papeles)\b",
        "descuentos": r"\b(descuentos?|convenios?|becas?|rebajas?)\b",
        "medios_pago": r"\b(numero de cuenta|cuenta bancaria|deposit\w*|transferencia\w*|qr|"
        r"(como|donde) (puedo )?pagar|formas? de pago|medios? de pago)\b",
        "inscripcion": r"\b(inscrib\w*|inscripci\w*|matricul\w*|postul\w*)\b",
        "inversion": r"\b(cuanto (cuesta|sale|vale)|costos?|precios?|inversion|cuotas?|"
        r"mensualidad\w*|pago inicial)\b",
        "fechas": r"\b(cuando (empieza|inicia|comienza|termina|finaliza|acaba)|hasta cuando|"
        r"fechas?|cuanto dura|duracion)\b",
        "modalidad": r"\b(modalidad|virtual|presencial|semipresencial|en linea|online|"
        r"horarios?|en vivo)\b",
        "docentes": r"\b(docentes?|profesor\w*|catedratic\w*|plantel|"
        r"quien(es)? (dicta|dictan|ensena|ensenan|da|dan)\b)",
        "malla": r"\b(modulos|malla|plan de estudios?|materias|asignaturas)\b",
        "despedida": r"\b(gracias|hasta luego|adios|chau|eso (es|era|seria) todo)\b",
        "informacion_general": r"\b(informacion|info|detalles|me interesa)\b",
    }.items()
}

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
