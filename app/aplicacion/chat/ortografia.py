"""Corrección de errores de escritura leves, para reconocer el tema de un mensaje.

«progrmas», «foyeto» o «inscripcoin» no coinciden con ninguna regla y los embeddings
tampoco los entienden: una palabra sola, mal escrita, no se parece a ninguna frase de
ejemplo. Aquí se reemplaza cada palabra desconocida por la palabra conocida más
parecida, si hay una sola a distancia 1 (2 en palabras largas).

- **Vocabulario:** las palabras de las frases de ejemplo y de las reglas de
  temas.py. Es mantenible: al agregar un ejemplo o una palabra a una regla, también
  se aprende a corregirla; no hay una lista aparte que actualizar.
- **Comparación fonética:** antes de medir la distancia, se igualan las letras que
  en el español de Bolivia suenan igual (ll/y, v/b, z/s, ce/se, ca/ka, h muda). Así
  «foyeto» es «folleto» y «inbersion» es «inversion».
- **Distancia de Damerau-Levenshtein:** cuenta letras cambiadas, de más, de menos o
  intercambiadas («inscripcoin» → «inscripcion» es un solo intercambio).
- Solo se corrigen palabras de 5 letras o más: las cortas tienen demasiadas vecinas
  («dura», «cura»). La primera letra debe coincidir (casi nadie se equivoca en ella).
  Si dos palabras conocidas quedan igual de cerca, no se corrige.

interpretacion.detectar_temas usa el texto corregido solo como segundo intento,
cuando el original no se reconoce: lo que ya funcionaba no cambia.
"""

import re
from functools import lru_cache

from app.aplicacion.chat.temas import EJEMPLOS_TEMAS, PATRONES_TEMAS
from app.aplicacion.texto import palabras, sin_tildes

LONGITUD_MINIMA = 5
# Desde aquí se toleran dos errores. Con 8 o 9 letras, dos errores convierten una palabra
# correcta que el chat no conoce en otra: «inyeccion» quedaba a dos de «inversion».
LONGITUD_LARGA = 10

PALABRA = re.compile(r"[a-zñ]+")

SONIDOS_IGUALES = [
    (re.compile(r"h"), ""),
    (re.compile(r"ll"), "y"),
    (re.compile(r"v"), "b"),
    (re.compile(r"z"), "s"),
    (re.compile(r"c(?=[ei])"), "s"),
    (re.compile(r"qu(?=[ei])"), "k"),
    (re.compile(r"c"), "k"),
]


def clave_fonetica(palabra: str) -> str:
    for patron, reemplazo in SONIDOS_IGUALES:
        palabra = patron.sub(reemplazo, palabra)
    return palabra


def distancia(a: str, b: str, maximo: int) -> int:
    """Distancia de Damerau-Levenshtein (intercambios contiguos incluidos). Devuelve
    maximo + 1 en cuanto sabe que la supera, para no calcular de más."""
    if abs(len(a) - len(b)) > maximo:
        return maximo + 1
    anterior2: list[int] = []
    anterior = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        actual = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            costo = 0 if a[i - 1] == b[j - 1] else 1
            actual[j] = min(anterior[j] + 1, actual[j - 1] + 1, anterior[j - 1] + costo)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                actual[j] = min(actual[j], anterior2[j - 2] + 1)
        if min(actual) > maximo:
            return maximo + 1
        anterior2, anterior = anterior, actual
    return anterior[-1]


def _palabras_de_las_reglas() -> set[str]:
    """Las palabras escritas tal cual en las expresiones de temas.py: las secuencias de
    letras del patrón. Las raíces («inscripci» de «inscripci\\w*») también entran: una
    palabra corregida hacia una raíz la sigue reconociendo la regla."""
    return {p for patron in PATRONES_TEMAS.values() for p in re.findall(r"[a-zñ]{3,}", patron.pattern)}


@lru_cache(maxsize=1)
def vocabulario() -> frozenset[str]:
    ejemplos = {p for frases in EJEMPLOS_TEMAS.values() for frase in frases for p in palabras(frase)}
    return frozenset(ejemplos | _palabras_de_las_reglas())


@lru_cache(maxsize=1)
def _corregibles() -> tuple[tuple[str, str], ...]:
    """Las palabras conocidas hacia las que se corrige, con su clave fonética."""
    return tuple((p, clave_fonetica(p)) for p in sorted(vocabulario()) if len(p) >= LONGITUD_MINIMA - 1)


@lru_cache(maxsize=4096)
def corregir_palabra(palabra: str) -> str:
    """La palabra conocida más parecida, o la misma si no hay una sola. La distancia es
    la menor entre la escrita y la fonética: «gracais» es un intercambio de letras
    (aunque la c cambie de sonido) y «foyeto» suena igual que «folleto»."""
    if len(palabra) < LONGITUD_MINIMA or palabra in vocabulario():
        return palabra
    clave = clave_fonetica(palabra)
    maximo = 2 if len(palabra) >= LONGITUD_LARGA else 1
    mejor, candidatas = maximo + 1, set[str]()
    for otra, clave_otra in _corregibles():
        if otra[0] != palabra[0] and clave_otra[0] != clave[0]:
            continue
        d = min(distancia(palabra, otra, maximo), distancia(clave, clave_otra, maximo))
        if d < mejor:
            mejor, candidatas = d, {otra}
        elif d == mejor:
            candidatas.add(otra)
    if mejor > maximo or len(candidatas) != 1:
        return palabra
    return candidatas.pop()


def corregir(texto: str) -> str:
    """El texto en minúsculas y sin tildes, con las palabras desconocidas corregidas."""
    return PALABRA.sub(lambda m: corregir_palabra(m.group(0)), sin_tildes(texto))
