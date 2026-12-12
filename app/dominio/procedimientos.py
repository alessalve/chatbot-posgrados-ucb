"""Reglas de lo que el panel escribe sobre la inscripción y la titulación: pasos,
requisitos, perfiles de postulante y contactos institucionales.

Python puro: se prueba sin base de datos (tests/test_procedimientos_dominio.py). La base
repite lo esencial como última barrera: marcadores conocidos, orden único, plazo solo en
documentos no indispensables, al menos un correo o un teléfono en cada contacto.
"""

import re
import unicodedata
from dataclasses import dataclass

from app.dominio.convocatorias import LONGITUD_MAXIMA_TEXTO_CORTO, _texto
from app.dominio.docencia import normalizar_telefono
from app.dominio.errores import ReglaIncumplida
from app.dominio.seguridad import FORMA_CORREO

# Datos que el chat completa al publicar un paso. Son los que admite el CHECK de cada
# tabla (pasos_marcadores_conocidos y pasos_titulacion_marcadores_conocidos).
MARCADORES_INSCRIPCION = {
    "formulario": "el enlace del formulario de inscripción",
    "planes": "el pago inicial de cada plan de la convocatoria",
    "coordinador": "quien coordina las consultas del programa, con su teléfono",
}
MARCADORES_TITULACION = {
    "carrera": "el nombre de la carrera del programa",
    "director": "quien dirige la carrera",
    "responsable": "la persona responsable académica de la carrera",
    "coordinador": "quien coordina las consultas del programa, con su teléfono",
}

ORDEN_MAXIMO = 999


def exigir_marcadores(texto: str, permitidos: dict[str, str]) -> None:
    """Entre llaves solo puede ir un dato que el chat sabe completar: «{formulario}».

    Cualquier otra llave se rechaza aquí con un mensaje claro, antes de que lo haga la
    base: el chat no publicaría «{agenda}» tal cual."""
    for llave in re.finditer(r"\{", texto):
        if not any(texto.startswith(f"{{{nombre}}}", llave.start()) for nombre in permitidos):
            fragmento = re.match(r"\{[^{}\s]{0,30}\}?", texto[llave.start():]).group()
            opciones = ", ".join(f"{{{nombre}}}" for nombre in permitidos)
            raise ReglaIncumplida(f"El chat no sabe completar «{fragmento}». Entre llaves solo puede ir: {opciones}.")


@dataclass(frozen=True)
class DatosPaso:
    """Un paso de la inscripción (por tipo de programa) o de la titulación (por carrera).

    El número de orden no es solo una posición en la lista: el chat intercala los pasos
    de titulación con los de inscripción por ese número (dominio/inscripcion.py). Por eso
    se escribe, no se renumera al borrar o mover otro paso."""

    orden: int | None
    instruccion: str | None

    def validados(self, marcadores: dict[str, str]) -> "DatosPaso":
        if self.orden is None:
            raise ReglaIncumplida("Escribe el número de orden del paso.")
        if not 1 <= self.orden <= ORDEN_MAXIMO:
            raise ReglaIncumplida(f"El número de orden va de 1 a {ORDEN_MAXIMO}.")
        instruccion = _texto(self.instruccion, "Instrucción")
        if instruccion is None:
            raise ReglaIncumplida("Escribe la instrucción del paso.")
        exigir_marcadores(instruccion, marcadores)
        return DatosPaso(self.orden, instruccion)


@dataclass(frozen=True)
class DatosRequisito:
    """Un documento que se pide para inscribirse.

    Regla de los requisitos (03/12/2026, ver requisitos_por_condicion): sin un documento
    indispensable la inscripción no se acepta; los demás pueden entregarse después,
    dentro de su plazo si lo tienen. Por eso el plazo solo va en los no indispensables."""

    documento: str | None
    detalle: str | None = None
    plazo_entrega: str | None = None
    indispensable: bool = False
    # Plantilla que el chat adjunta con este requisito (etapa 6); por ejemplo, el
    # formulario de titulación vía diplomado. Que sea una plantilla vigente lo comprueba
    # el caso de uso, que ve la base.
    archivo_id: int | None = None

    def validados(self) -> "DatosRequisito":
        documento = _texto(self.documento, "Documento", LONGITUD_MAXIMA_TEXTO_CORTO)
        if documento is None:
            raise ReglaIncumplida("Escribe el nombre del documento.")
        plazo = _texto(self.plazo_entrega, "Plazo de entrega", LONGITUD_MAXIMA_TEXTO_CORTO)
        if self.indispensable and plazo:
            raise ReglaIncumplida("Un documento indispensable se entrega con la inscripción: no lleva plazo. "
                                  "Borra el plazo o desmarca «Indispensable».")
        return DatosRequisito(documento, _texto(self.detalle, "Detalle"), plazo, self.indispensable,
                              self.archivo_id)


@dataclass(frozen=True)
class DatosPerfil:
    """Un perfil de postulante: la opción con la que alguien se inscribe."""

    nombre: str | None
    descripcion: str | None

    def validados(self) -> "DatosPerfil":
        nombre = _texto(self.nombre, "Nombre", LONGITUD_MAXIMA_TEXTO_CORTO)
        if nombre is None:
            raise ReglaIncumplida("Escribe el nombre del perfil.")
        descripcion = _texto(self.descripcion, "Descripción", LONGITUD_MAXIMA_TEXTO_CORTO)
        if descripcion is None:
            raise ReglaIncumplida("Escribe a quién corresponde el perfil; por ejemplo: "
                                  "Egresado de la Universidad Católica Boliviana.")
        return DatosPerfil(nombre, descripcion)


def codigo_de_perfil(nombre: str) -> str:
    """El código interno de un perfil nuevo, a partir de su nombre: «Alumni UCB» →
    «alumni_ucb». Cumple el dominio codigo_catalogo (minúsculas y guion bajo). No cambia
    al renombrar el perfil: las conversaciones e inscripciones lo guardan por su id."""
    sin_tildes = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode()
    codigo = re.sub(r"[^a-z]+", "_", sin_tildes.lower()).strip("_")
    return codigo or "perfil"


@dataclass(frozen=True)
class DatosContacto:
    """Una persona a quien el chat deriva consultas de titulación o administrativas."""

    tipo_id: int | None
    nombre: str | None
    cargo: str | None = None
    correo: str | None = None
    telefono: str | None = None

    def validados(self) -> "DatosContacto":
        if self.tipo_id is None:
            raise ReglaIncumplida("Elige el tema del contacto.")
        nombre = _texto(self.nombre, "Nombre", LONGITUD_MAXIMA_TEXTO_CORTO)
        if nombre is None:
            raise ReglaIncumplida("Escribe el nombre del contacto.")
        correo = (_texto(self.correo, "Correo", LONGITUD_MAXIMA_TEXTO_CORTO) or "").lower() or None
        if correo and not FORMA_CORREO.match(correo):
            raise ReglaIncumplida("El correo no tiene una forma válida; por ejemplo: nombre@ucb.edu.bo.")
        telefono = normalizar_telefono(self.telefono)
        if correo is None and telefono is None:
            raise ReglaIncumplida("Escribe al menos un correo o un teléfono: el chat los da para consultar.")
        return DatosContacto(self.tipo_id, nombre, _texto(self.cargo, "Cargo", LONGITUD_MAXIMA_TEXTO_CORTO),
                             correo, telefono)

