"""Interpretación del texto: temas, programa, perfil y opciones numeradas.

Solo lee el texto; no consulta la base ni decide la respuesta.
"""

import re

from app.aplicacion.chat.temas import PATRONES_TEMAS, SALUDO, TEMAS_SOLO_POR_REGLA
from app.aplicacion.modelos import ConvocatoriaVigente, FichaConvocatoria
from app.aplicacion.puertos import ClasificadorTemas
from app.aplicacion.texto import palabras, sin_tildes  # noqa: F401 (sin_tildes también se usa en pruebas)
from app.dominio.inscripcion import PerfilPostulante

MAXIMO_TEMAS_POR_MENSAJE = 2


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


def tema_por_regla(fragmento: str) -> str | None:
    """Primer tema (en orden de prioridad) cuyas palabras clave aparecen en el fragmento."""
    normalizado = sin_tildes(fragmento)
    return next((tema for tema, patron in PATRONES_TEMAS.items() if patron.search(normalizado)), None)


# Temas que no piden un dato concreto: no alcanzan para ignorar el perfil mencionado.
TEMAS_GENERALES = frozenset({"informacion_general", "despedida"})


def pide_dato_concreto(texto: str) -> bool:
    """True si alguna regla por palabras clave reconoce un tema concreto en el texto
    (fechas, inversión…). Lo que solo detectan los embeddings no cuenta: es una
    señal aproximada frente a la mención exacta de un perfil."""
    return any(
        (tema := tema_por_regla(fragmento)) is not None and tema not in TEMAS_GENERALES
        for fragmento in segmentos(SALUDO.sub("", texto, count=1))
    )


def detectar_temas(clasificador: ClasificadorTemas, texto: str, umbral: float) -> list[str]:
    """Hasta dos temas, en el orden en que aparecen en el mensaje, más el saludo
    al inicio si la persona saludó.

    Clasificación híbrida, por fragmento:
    1. reglas por palabras clave (exactas y explicables);
    2. si ninguna aplica, embeddings contra las frases de ejemplo (reconocen
       paráfrasis). Saludo y despedida no se aceptan por embeddings.
    """

    def por_embeddings(fragmento: str) -> str | None:
        puntajes = {
            tema: puntaje
            for tema, puntaje in clasificador.puntuar(fragmento).items()
            if tema not in TEMAS_SOLO_POR_REGLA
        }
        if not puntajes:
            return None
        tema, puntaje = max(puntajes.items(), key=lambda par: par[1])
        return tema if puntaje >= umbral else None

    temas: list[str] = []
    saludo = SALUDO.match(texto)
    if saludo:
        texto = texto[saludo.end():]

    fragmentos = segmentos(texto)
    for fragmento in fragmentos:
        tema = tema_por_regla(fragmento)
        # Con un solo fragmento, los embeddings se aplican abajo al texto entero.
        if tema is None and len(fragmentos) > 1:
            tema = por_embeddings(fragmento)
        if tema and tema not in temas:
            temas.append(tema)

    if not temas and fragmentos:
        tema = por_embeddings(texto)
        if tema:
            temas.append(tema)

    temas = temas[:MAXIMO_TEMAS_POR_MENSAJE]
    return ["saludo", *temas] if saludo else temas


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
    ("titulacion_diplomado", r"\b(titul(ar|arme|arse|arte|andome|acion)|titulo por diplomado)\b"),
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


# Palabras de un nombre que no bastan para reconocer a una persona.
PALABRAS_COMUNES_NOMBRES = {"de", "del", "la", "las", "los", "y", "san", "santa"}


def detectar_docentes(texto: str, ficha: FichaConvocatoria) -> list[str]:
    """Docentes de la convocatoria que el mensaje nombra («galaburda»,
    «el profesor Ojalvo»). Basta una palabra del nombre de al menos 4 letras."""
    del_mensaje = set(palabras(texto))
    nombrados: list[str] = []
    for modulo in ficha.modulos:
        for docente in modulo.docentes:
            distintivas = {
                p for p in palabras(docente) if len(p) >= 4 and p not in PALABRAS_COMUNES_NOMBRES
            }
            if distintivas & del_mensaje and docente not in nombrados:
                nombrados.append(docente)
    return nombrados


# --- Datos de contacto -------------------------------------------------------------------

NUMERO = re.compile(r"\+?\d[\d\s\-.()]{6,18}\d")


def extraer_telefono(texto: str) -> str | None:
    """Celular en formato internacional (+591…). Ocho dígitos que empiezan con 6 o 7
    son un celular boliviano; con «+», se acepta el código de cualquier país."""
    for coincidencia in NUMERO.finditer(texto):
        escrito = coincidencia.group(0).strip()
        digitos = re.sub(r"\D", "", escrito)
        if escrito.startswith("+"):
            if 8 <= len(digitos) <= 15 and digitos[0] != "0":
                return f"+{digitos}"
        elif len(digitos) == 8 and digitos[0] in "67":
            return f"+591{digitos}"
        elif len(digitos) == 11 and digitos.startswith("591") and digitos[3] in "67":
            return f"+{digitos}"
    return None


RELLENO_CONTACTO = re.compile(
    r"\b(mi nombre es|me llamo|soy|mi (numero|celular|cel|whatsapp)( es)?|numero|celular|cel|"
    r"whatsapp|telefono|es|y|mi)\b"
)
# Palabras que nunca son un nombre: respuestas breves y perfiles.
NO_SON_NOMBRE = {"hola", "gracias", "no", "si", "ok", "bueno", "claro", "listo",
                 "egresado", "egresada", "alumni", "estudiante", "externo", "externa"}


def extraer_nombre(texto: str) -> str | None:
    """Nombre de la persona en una respuesta como «Ana Pérez, 71234567» o «me llamo Ana».
    Una pregunta o un tema reconocido no es un nombre: es una consulta nueva."""
    if "?" in texto or tema_por_regla(texto) is not None:
        return None
    sin_numero = NUMERO.sub(" ", texto)
    restante = RELLENO_CONTACTO.sub(" ", sin_tildes(sin_numero))
    # Se toman las palabras del texto original (con sus tildes) que sobrevivieron.
    conservar = set(re.findall(r"[a-z]+", restante))
    partes = [p for p in re.findall(r"[^\W\d_]+", sin_numero) if sin_tildes(p) in conservar]
    if not 1 <= len(partes) <= 6 or any(sin_tildes(p) in NO_SON_NOMBRE for p in partes):
        return None
    return " ".join(
        p.lower() if i and sin_tildes(p) in PALABRAS_COMUNES_NOMBRES else p[:1].upper() + p[1:]
        for i, p in enumerate(partes)
    )


DECLINA = {"no", "no gracias", "prefiero no", "mejor no", "no quiero", "ahora no", "no por ahora",
           "no gracias prefiero no"}


def declina_datos(texto: str) -> bool:
    """«No», «no, gracias», «prefiero no»: la persona no quiere dejar sus datos."""
    return " ".join(palabras(texto)) in DECLINA
