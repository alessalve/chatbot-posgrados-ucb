"""Reglas de la información académica que se gestiona desde el panel: los módulos de
una convocatoria (su contenido académico) y los docentes.

Python puro: se prueba sin base de datos (tests/test_docencia_dominio.py). La base
repite lo esencial como última barrera (CHECK del teléfono y de la descripción, orden
único por convocatoria).
"""

import re
from dataclasses import dataclass

from app.dominio.convocatorias import LONGITUD_MAXIMA_TEXTO_CORTO, LONGITUD_MAXIMA_TEXTO_LARGO, _texto
from app.dominio.errores import ReglaIncumplida

# Mismo formato que el CHECK de docentes.telefono: internacional, con «+» y sin espacios.
FORMATO_TELEFONO = re.compile(r"^\+[1-9][0-9]{7,14}$")


def normalizar_telefono(valor: str | None) -> str | None:
    """Acepta el celular como se suele escribir y lo deja en formato internacional.

    «7123 4567» o «71234567» (Bolivia) → «+59171234567»; «+54 9 11 …» se conserva
    sin espacios. Vacío: sin teléfono (es opcional)."""
    if valor is None or not valor.strip():
        return None
    limpio = re.sub(r"[\s().-]", "", valor)
    if re.fullmatch(r"[67][0-9]{7}", limpio):
        limpio = f"+591{limpio}"
    elif re.fullmatch(r"591[67][0-9]{7}", limpio):
        limpio = f"+{limpio}"
    if not FORMATO_TELEFONO.match(limpio):
        raise ReglaIncumplida("El celular debe tener 8 dígitos (Bolivia) o empezar con + y el código de país.")
    return limpio


@dataclass(frozen=True)
class DatosDocente:
    nombre_completo: str | None
    grado_academico: str | None = None
    telefono: str | None = None

    def validados(self) -> "DatosDocente":
        nombre = _texto(self.nombre_completo, "Nombre completo", LONGITUD_MAXIMA_TEXTO_CORTO)
        if nombre is None:
            raise ReglaIncumplida("Escribe el nombre completo del docente.")
        return DatosDocente(
            # Espacios internos simples: así «Ana  Pérez» y «Ana Pérez» se reconocen como la misma persona.
            " ".join(nombre.split()),
            _texto(self.grado_academico, "Grado académico", LONGITUD_MAXIMA_TEXTO_CORTO),
            normalizar_telefono(self.telefono),
        )


@dataclass(frozen=True)
class DatosModulo:
    """Un elemento del contenido académico: módulo, diplomado (en una maestría) o trabajo final.

    La descripción es lo que el chat usa para responder preguntas de contenido: si está
    vacía, el módulo aparece en la lista, pero el chat no puede explicar qué se ve en él."""

    nombre: str | None
    tipo_id: int | None
    descripcion: str | None = None
    docentes: tuple[int, ...] = ()

    def validados(self) -> "DatosModulo":
        nombre = _texto(self.nombre, "Nombre", LONGITUD_MAXIMA_TEXTO_CORTO)
        if nombre is None:
            raise ReglaIncumplida("Escribe el nombre del módulo.")
        if self.tipo_id is None:
            raise ReglaIncumplida("Elige el tipo de contenido.")
        # Sin repetir, en el orden en que se marcaron.
        docentes = tuple(dict.fromkeys(self.docentes))
        return DatosModulo(nombre, self.tipo_id,
                           _texto(self.descripcion, "Descripción", LONGITUD_MAXIMA_TEXTO_LARGO), docentes)
