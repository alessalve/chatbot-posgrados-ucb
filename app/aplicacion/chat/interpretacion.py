"""Interpretación del texto: temas, programa, perfil y opciones numeradas.

Solo lee el texto; no consulta la base ni decide la respuesta.
"""

import re

from app.aplicacion.chat.ortografia import corregir
from app.aplicacion.chat.temas import PATRONES_TEMAS, SALUDO, TEMAS_SOLO_POR_REGLA, absorbe
from app.aplicacion.modelos import ConvocatoriaVigente, FichaConvocatoria
from app.aplicacion.puertos import ClasificadorTemas
from app.aplicacion.texto import palabras, sin_tildes  # noqa: F401 (sin_tildes también se usa en pruebas)
from app.dominio.inscripcion import PerfilPostulante

MAXIMO_TEMAS_POR_MENSAJE = 3


OPCION_NUMERICA = re.compile(r"^\s*(?:la\s+)?(?:opci[oó]n\s*)?(\d{1,2})\s*[.)]?\s*$", re.I)


def numero_de_opcion(texto: str) -> int | None:
    coincidencia = OPCION_NUMERICA.match(texto)
    return int(coincidencia.group(1)) if coincidencia else None


# Separa «¿cuánto cuesta, cuándo empieza y cuál es el horario?» en tres consultas.
# Solo corta en « y » o en una coma si la sigue una palabra interrogativa, para no
# partir «desarrollo y operaciones» ni «Calidad, Seguridad y Medio Ambiente».
INTERROGATIVA = r"(?=(?:cu[aá]n\w*|cu[aá]l\w*|c[oó]mo|qu[eé]|d[oó]nde|qui[eé]n\w*|hay|tienen|me)\b)"
SEPARADOR = re.compile(rf"[?¿!.;\n]+|\s+y\s+{INTERROGATIVA}|,\s*{INTERROGATIVA}", re.I)


def segmentos(texto: str) -> list[str]:
    partes = [s.strip(" ,") for s in SEPARADOR.split(texto) if s and s.strip(" ,")]
    return [s for s in partes if re.search(r"\w", s)]


# Titulación vía diplomado: usar el diplomado como modalidad para titularse de la
# carrera. Es un perfil de inscripción, no el trámite de titulación del posgrado
# («¿cómo me titulo?», que se responde con la guía).
VIA_DIPLOMADO = re.compile(
    r"\btitul\w*\s+(?:(?:via|por|con|mediante|a traves de)\s+)?(?:(?:el|un|este|la)\s+)?dipl\w*"
)


def temas_por_regla(fragmento: str) -> list[str]:
    """Todos los temas cuyas palabras clave aparecen en el fragmento, en el orden en
    que aparecen. Las reglas se revisan en orden de prioridad:
    - una coincidencia que se superpone con otra ya aceptada se descarta («público
      objetivo» es público objetivo, no también objetivo);
    - un tema absorbe a los que solo acompañan su pregunta (ver temas.ABSORBE):
      «¿qué requisitos hay para inscribirse?» es requisitos, no también inscripción.
    """
    normalizado = sin_tildes(fragmento)
    via_diplomado = VIA_DIPLOMADO.search(normalizado) is not None
    aceptados: list[tuple[int, int, str]] = []
    for tema, patron in PATRONES_TEMAS.items():
        if tema == "titulacion" and via_diplomado:
            continue  # el perfil de inscripción, no el trámite
        coincidencia = patron.search(normalizado)
        if coincidencia is None:
            continue
        inicio, fin = coincidencia.span()
        if any(inicio < f and i < fin for i, f, _ in aceptados):
            continue
        aceptados.append((inicio, fin, tema))
    temas = [tema for _, _, tema in sorted(aceptados)]
    absorbidos = {otro for tema in temas for otro in absorbe(tema) if otro != tema}
    return [t for t in temas if t not in absorbidos]


def tema_por_regla(fragmento: str) -> str | None:
    """El primer tema que reconocen las reglas en el fragmento, o None."""
    temas = temas_por_regla(fragmento)
    return temas[0] if temas else None


# Temas que no piden un dato concreto: no alcanzan para ignorar el perfil mencionado.
TEMAS_GENERALES = frozenset({"informacion_general", "despedida"})


def pide_dato_concreto(texto: str) -> bool:
    """True si alguna regla por palabras clave reconoce un tema concreto en el texto
    (fechas, inversión…). Lo que solo detectan los embeddings no cuenta: es una
    señal aproximada frente a la mención exacta de un perfil."""
    return any(
        tema not in TEMAS_GENERALES
        for fragmento in segmentos(SALUDO.sub("", texto, count=1))
        for tema in temas_por_regla(fragmento)
    )


def detectar_temas(clasificador: ClasificadorTemas, texto: str, umbral: float) -> list[str]:
    """Hasta dos temas, en el orden en que aparecen en el mensaje, más el saludo
    al inicio si la persona saludó.

    Clasificación híbrida, por fragmento:
    1. reglas por palabras clave (exactas y explicables);
    2. si ninguna aplica, embeddings contra las frases de ejemplo (reconocen
       paráfrasis). Saludo y despedida no se aceptan por embeddings.
    En los dos pasos, si el texto tal como llegó no se reconoce, se intenta otra vez
    con los errores de escritura leves corregidos («foyeto», «progrmas»; ver
    ortografia.py). Es solo un segundo intento: lo que ya se reconocía no cambia.
    """

    def puntaje_maximo(texto: str) -> tuple[str, float] | None:
        puntajes = {
            tema: puntaje
            for tema, puntaje in clasificador.puntuar(texto).items()
            if tema not in TEMAS_SOLO_POR_REGLA
        }
        return max(puntajes.items(), key=lambda par: par[1]) if puntajes else None

    def por_embeddings(fragmento: str) -> str | None:
        intentos = [fragmento]
        corregido = corregir(fragmento)
        if corregido != sin_tildes(fragmento):  # el segundo intento, solo si algo se corrigió
            intentos.append(corregido)
        for texto in intentos:
            mejor = puntaje_maximo(texto)
            if mejor and mejor[1] >= umbral:
                return mejor[0]
        return None

    def por_reglas(fragmento: str) -> list[str]:
        return temas_por_regla(fragmento) or temas_por_regla(corregir(fragmento))

    temas: list[str] = []
    saludo = SALUDO.match(texto)
    if saludo:
        texto = texto[saludo.end():]

    fragmentos = segmentos(texto)
    for fragmento in fragmentos:
        encontrados = por_reglas(fragmento)
        # Con un solo fragmento, los embeddings se aplican abajo al texto entero. Un
        # fragmento que solo dice quién es la persona («soy docente de la UCB») no es
        # una pregunta: los embeddings lo confundirían con el tema de los docentes.
        if not encontrados and len(fragmentos) > 1 and detectar_perfil(fragmento) is None:
            encontrados = [t for t in [por_embeddings(fragmento)] if t]
        temas.extend(t for t in encontrados if t not in temas)

    if not temas and fragmentos:
        tema = por_embeddings(texto)
        if tema:
            temas.append(tema)

    # «Me interesa el diplomado de robótica. ¿A qué hora son las clases?»: con una
    # pregunta concreta, el resto del mensaje solo presenta el interés.
    if len(temas) > 1 and "informacion_general" in temas:
        temas.remove("informacion_general")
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


# Palabras que acompañan al nombre de un programa sin pedir un dato concreto.
RELLENO_PROGRAMA = {
    "info", "informacion", "sobre", "acerca", "quiero", "quisiera", "me", "interesa",
    "saber", "mas", "por", "favor", "hola", "buenas", "buenos", "dias", "tardes", "noches",
    "el", "la", "un", "una", "que", "es", "tal", "cuentame", "dame", "detalles", "necesito",
    "busco", "general", "generales",
}


def mencion_clara(texto: str, convocatoria: ConvocatoriaVigente) -> bool:
    """¿El mensaje nombra ese programa sin dudas? Dos palabras distintivas de su nombre
    («ciencia de datos»), o solo el programa («diplomado de robótica»). Una palabra
    dentro de otra pregunta («¿el diplomado incluye base de datos?») es dudosa."""
    distintivas = set(palabras(convocatoria.programa)) - PALABRAS_GENERICAS
    return len(distintivas & set(palabras(texto))) >= 2 or solo_nombra_programa(texto, [convocatoria])


def solo_nombra_programa(texto: str, nombradas: list[ConvocatoriaVigente]) -> bool:
    """«diplomado de ciberseguridad», «info del diplomado de robótica»: el mensaje solo
    nombra el programa. Los embeddings no deben adivinar un tema en ese caso."""
    restantes = set(palabras(texto)) - PALABRAS_GENERICAS - RELLENO_PROGRAMA
    for convocatoria in nombradas:
        restantes -= set(palabras(convocatoria.programa))
    return bool(nombradas) and not restantes


# Palabras de cortesía que acompañan un saludo sin consultar nada («hola, ¿cómo está?»).
CORTESIA = {"como", "estas", "esta", "usted", "ustedes", "todo", "bien"}


def tiene_consulta(texto: str) -> bool:
    """¿El mensaje dice algo además del saludo, la cortesía y el relleno? «Hola, buenas
    tardes» no; «Hola, ¿vamos a hacer pentesting?» sí (decisión del 09/12/2026: un
    saludo no tapa la pregunta que lo acompaña)."""
    resto = SALUDO.sub("", texto, count=1)
    return bool(set(palabras(resto)) - RELLENO_PROGRAMA - PALABRAS_GENERICAS - CORTESIA)


# Palabras que pueden ir entre el nombre del programa y lo que lo precede o lo une.
CONECTORES_MENCION = {"de", "del", "en", "y", "la", "el", "los", "las"}
ANTES_DE_MENCION = {"en", "de", "del", "sobre", "para", "al", "el", "la", "este", "ese"}


def quitar_mencion(texto: str, nombradas: list[ConvocatoriaVigente]) -> str:
    """Quita del texto la mención explícita del programa para que la pregunta llegue
    limpia a la detección de temas y al RAG (decisión del 09/12/2026):
    «quiero saber si en el diplomado de robótica se programa PLC» → «quiero saber si se
    programa PLC».

    Una mención es lo mismo que reconoce detectar_programas: dos palabras distintivas
    del nombre seguidas, o una junto a «diplomado», «maestría», etc. Una palabra del
    nombre suelta no se quita: en Ciberseguridad de Desarrollo y Operaciones,
    «¿veremos desarrollo seguro?» conserva «desarrollo»."""
    if not nombradas:
        return texto
    nombre = set().union(*(set(palabras(c.programa)) for c in nombradas))
    distintivas = nombre - PALABRAS_GENERICAS
    piezas = re.findall(r"\w+|\W+", texto)
    indices = [i for i, pieza in enumerate(piezas) if re.match(r"\w", pieza)]
    claves = [sin_tildes(piezas[i]) for i in indices]

    def del_nombre(clave: str) -> bool:
        return clave in nombre or clave in TIPOS_DE_PROGRAMA or clave in CONECTORES_MENCION

    quitar: set[int] = set()
    j = 0
    while j < len(claves):
        if claves[j] not in distintivas and claves[j] not in TIPOS_DE_PROGRAMA:
            j += 1
            continue
        fin = j
        while fin + 1 < len(claves) and del_nombre(claves[fin + 1]):
            fin += 1
        while fin > j and claves[fin] in CONECTORES_MENCION and claves[fin] not in distintivas:
            fin -= 1  # la mención no termina en «de» ni en «y»
        racha = claves[j:fin + 1]
        aciertos = len(set(racha) & distintivas)
        if aciertos >= 2 or (aciertos == 1 and any(c in TIPOS_DE_PROGRAMA for c in racha)):
            inicio = j
            while inicio > 0 and claves[inicio - 1] in ANTES_DE_MENCION:
                inicio -= 1
            quitar.update(range(indices[inicio], indices[fin] + 1))
            j = fin + 1
        else:
            j += 1

    if not quitar:
        return texto
    limpio = "".join(pieza for i, pieza in enumerate(piezas) if i not in quitar)
    limpio = re.sub(r"\s+([?.,;!])", r"\1", " ".join(limpio.split()))
    limpio = re.sub(r"([¿¡])\s+", r"\1", limpio)
    return re.sub(r"^[\s,;.]+|(?<=[,;])[,;]+", "", limpio)


# El orden importa: «egresado de otra universidad» es externo, no alumni, y «docente
# de la UCB» es personal de la universidad, aunque también haya egresado de ella.
PATRONES_PERFIL = [
    ("externo", r"\b(otra universidad|no soy (egresad[oa] )?de la ucb|extern[oa])\b"),
    ("personal_ucb", r"\b(docentes?|profesor(es|a|as)?|administrativ[oa]s?|funcionari[oa]s?|"
     r"personal|trabajo|trabajamos) (de|en) (la )?(ucb|universidad|catolica)\b"),
    ("titulacion_diplomado", VIA_DIPLOMADO.pattern + r"|\bpor titulacion\b|\bmodalidad de titulacion\b"),
    ("alumni", r"\b(egresad[oa]s?|alumni|ex ?alumn[oa]s?)\b"),
    ("corporativo", r"\b(corporativ[oa]s?|somos (un grupo|varios|\d+)|"
     r"de (mi|nuestra|la misma) (empresa|institucion|organizacion))\b"),
]


# Perfil por el que se pregunta en una consulta de descuentos, aunque la persona no diga
# que lo tiene: «¿hay descuento para administrativos?» pregunta por el de personal_ucb
# (decisión del 09/12/2026: se responde con el descuento por el que se consulta).
PERFILES_EN_DESCUENTOS = [
    ("personal_ucb", r"\b(docentes?|profesor\w*|administrativ\w*|funcionari\w*|personal de la ucb)\b"),
    ("alumni", r"\b(egresad\w*|alumni|ex ?alumn\w*)\b"),
    ("corporativo", r"\b(corporativ\w*|grupal\w*|grupos?|empresas?|institucion\w*)\b"),
    ("externo", r"\b(extern\w*|otra universidad)\b"),
]
# «¿Hay descuento por pronto pago?» pregunta solo por el del pago al contado.
PIDE_CONTADO = re.compile(r"\b(al contado|pronto pago|pago (total|completo|unico)|un solo pago)\b")


def perfil_consultado(texto: str) -> str | None:
    """El perfil del que habla una pregunta de descuentos (se diga o no «soy …»)."""
    normalizado = sin_tildes(texto)
    return detectar_perfil(texto) or next(
        (perfil for perfil, patron in PERFILES_EN_DESCUENTOS if re.search(patron, normalizado)), None
    )


def pide_contado(texto: str) -> bool:
    return bool(PIDE_CONTADO.search(sin_tildes(texto)))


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
