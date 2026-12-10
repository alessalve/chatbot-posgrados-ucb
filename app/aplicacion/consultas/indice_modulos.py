"""Índice invertido de los módulos: responde sin modelo de lenguaje cuando la
pregunta usa las mismas palabras que la malla.

Un índice invertido es un diccionario «palabra → módulos que la contienen», la
misma estructura que usan los buscadores de texto. Se construye una vez por
convocatoria y cada búsqueda cuesta unas pocas consultas al diccionario.

Regla de búsqueda (consulta AND): TODAS las palabras de contenido de la pregunta
deben aparecer en el nombre o la descripción de un mismo módulo. Solo se indexan
los módulos del programa que tienen descripción: un módulo sin descripción no
responde por su nombre solo (decisión del 09/12/2026). Si falta una sola
(«¿veremos desarrollo seguro en Python?»), no hay coincidencia literal y la
pregunta sigue al RAG, donde Qwen decide con la regla del tema concreto.
"""

from app.aplicacion.texto import palabras
from app.dominio.academico import DatosModulo

# Más módulos que esto significa que las palabras son demasiado generales
# («¿veremos seguridad?»): mejor que el RAG elija.
MAXIMO_COINCIDENCIAS = 2

# Palabras que no indican un contenido: forma de preguntar, artículos, verbos de
# «ver/aprender» y nombres genéricos. Se comparan sin tildes.
PALABRAS_VACIAS = frozenset(
    """
    a al algo alguna alguno ante como con cual cuales cuando de del donde e el en es esta
    este esto hay habra la las le les lo los me mi mis nos o para pero por que quien se
    sea ser sera si sobre son su sus tambien te tema temas tiene tienen u un una uno unos
    unas va vamos van voy y ya acerca puedo podre podremos podemos hacer haremos hare
    aprender aprendere aprenderemos aprendo ver vere veremos veran ve ven vemos estudia
    estudian estudiar estudiaremos estudiare estudio ensena ensenan ensenara ensenaran
    ensenar incluye incluyen incluira trata tratan tratara aborda abordan abordara toca
    tocan tocara ensenaremos llevar llevaremos llevare dictan dicta parte
    diplomado diplomados modulo modulos curso cursos programa clase clases materia materias
    contenido contenidos malla
    quiero quisiera saber gustaria consultar preguntar decir podria podrian puedes favor
    """.split()
)


def raiz(palabra: str) -> str:
    """Forma común de singular y plural: «riesgos» y «riesgo» → «riesgo»,
    «vulnerabilidades» → «vulnerabilidad»."""
    if len(palabra) > 4 and palabra.endswith("es") and palabra[-3] not in "aeiou":
        return palabra[:-2]
    if len(palabra) > 3 and palabra.endswith("s"):
        return palabra[:-1]
    return palabra


def terminos(texto: str) -> set[str]:
    return {raiz(p) for p in palabras(texto) if p not in PALABRAS_VACIAS and len(p) >= 3}


class IndiceModulos:
    def __init__(self, modulos: list[DatosModulo]):
        self.modulos = {m.orden: m for m in modulos if m.descripcion and m.descripcion.strip()}
        self.indice: dict[str, set[int]] = {}
        for orden, modulo in self.modulos.items():
            for termino in terminos(f"{modulo.nombre} {modulo.descripcion}"):
                self.indice.setdefault(termino, set()).add(orden)

    def buscar(self, pregunta: str) -> list[DatosModulo]:
        """Módulos que contienen todas las palabras de contenido de la pregunta."""
        buscados = terminos(pregunta)
        if not buscados or any(t not in self.indice for t in buscados):
            return []
        comunes = set.intersection(*(self.indice[t] for t in buscados))
        if not 1 <= len(comunes) <= MAXIMO_COINCIDENCIAS:
            return []
        return [self.modulos[orden] for orden in sorted(comunes)]
