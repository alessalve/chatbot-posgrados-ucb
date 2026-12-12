"""Reglas de las personas interesadas, su seguimiento y su inscripción (panel, etapa 7).

Python puro: se prueba sin base de datos (tests/test_interesados_dominio.py). La base
repite lo esencial como última barrera: teléfono internacional único, forma del
correo, estado del interés y una sola inscripción vigente por persona y convocatoria.

- **Persona:** nombre y celular obligatorios (el celular la identifica: es único).
  El resto es opcional y se completa cuando la coordinación lo sabe.
- **Seguimiento** (por convocatoria): estado del interés y notas.
- **Inscripción:** se confirma con un perfil y una fecha que no puede ser futura; se
  retira, no se borra (es historia académica).
- **Planilla:** cómo se leen «sí» y «no», el estado y las celdas con fórmula.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from app.dominio.convocatorias import LONGITUD_MAXIMA_TEXTO_CORTO, _texto
from app.dominio.docencia import normalizar_telefono
from app.dominio.errores import ReglaIncumplida

EstadoInteres = Literal["nuevo", "contactado", "descartado"]
ESTADOS_INTERES: dict[str, str] = {"nuevo": "Nuevo", "contactado": "Contactado", "descartado": "Descartado"}

LONGITUD_MAXIMA_NOTAS = 2000
# Mismo criterio que el dominio correo_electronico de la base.
FORMATO_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Bolivia no tiene horario de verano: siempre UTC−4.
ZONA_BOLIVIA = timezone(timedelta(hours=-4))


def sin_tildes(texto: str) -> str:
    """Minúsculas y sin tildes (el dominio no depende de la capa de aplicación)."""
    descompuesto = unicodedata.normalize("NFD", texto.casefold())
    return "".join(c for c in descompuesto if unicodedata.category(c) != "Mn")


def normalizar_correo(valor: str | None) -> str | None:
    correo = _texto(valor, "Correo", LONGITUD_MAXIMA_TEXTO_CORTO)
    if correo is None:
        return None
    correo = correo.lower()
    if not FORMATO_CORREO.match(correo):
        raise ReglaIncumplida("El correo no tiene la forma nombre@dominio (por ejemplo, ana@gmail.com).")
    return correo


@dataclass(frozen=True)
class DatosPersona:
    nombres: str | None
    telefono: str | None
    apellidos: str | None = None
    correo: str | None = None
    pais: str | None = None
    departamento_residencia: str | None = None
    lugar_titulacion: str | None = None

    def validados(self) -> "DatosPersona":
        nombres = _texto(self.nombres, "Nombres", LONGITUD_MAXIMA_TEXTO_CORTO)
        if nombres is None:
            raise ReglaIncumplida("Escribe el nombre de la persona.")
        telefono = normalizar_telefono(self.telefono)
        if telefono is None:
            raise ReglaIncumplida("Escribe el celular: es lo que identifica a la persona.")

        def corto(valor: str | None, campo: str) -> str | None:
            texto = _texto(valor, campo, LONGITUD_MAXIMA_TEXTO_CORTO)
            return " ".join(texto.split()) if texto else None

        return DatosPersona(
            " ".join(nombres.split()),
            telefono,
            corto(self.apellidos, "Apellidos"),
            normalizar_correo(self.correo),
            corto(self.pais, "País"),
            corto(self.departamento_residencia, "Departamento de residencia"),
            corto(self.lugar_titulacion, "Lugar de titulación"),
        )


@dataclass(frozen=True)
class DatosSeguimiento:
    estado: str = "nuevo"
    notas: str | None = None

    def validados(self) -> "DatosSeguimiento":
        if self.estado not in ESTADOS_INTERES:
            raise ReglaIncumplida("Elige el estado del interés: nuevo, contactado o descartado.")
        return DatosSeguimiento(self.estado, _texto(self.notas, "Notas", LONGITUD_MAXIMA_NOTAS))


def momento_de_confirmacion(fecha: date | None, ahora: datetime) -> datetime:
    """La inscripción se confirma hoy (con la hora exacta) o en una fecha pasada, que se
    registra a mediodía de Bolivia. Una fecha futura no: todavía no ocurrió."""
    hoy = ahora.astimezone(ZONA_BOLIVIA).date()
    if fecha is None or fecha == hoy:
        return ahora
    if fecha > hoy:
        raise ReglaIncumplida("La fecha de inscripción no puede ser futura.")
    return datetime.combine(fecha, time(12, 0), ZONA_BOLIVIA)


# --- Lectura de la planilla ---------------------------------------------------------------

SI = frozenset({"si", "s", "x", "yes", "1", "verdadero", "true"})
NO = frozenset({"no", "n", "0", "falso", "false", ""})


def leer_si_no(valor: str | None, campo: str) -> bool:
    texto = sin_tildes((valor or "").strip())
    if texto in SI:
        return True
    if texto in NO:
        return False
    raise ReglaIncumplida(f"«{campo}» debe ser «sí» o «no».")


def leer_estado(valor: str | None) -> str:
    """El estado como lo muestra la planilla («Contactado») o su código. Vacío: nuevo."""
    texto = sin_tildes((valor or "").strip())
    if not texto:
        return "nuevo"
    for codigo, nombre in ESTADOS_INTERES.items():
        if texto in (codigo, sin_tildes(nombre)):
            return codigo
    raise ReglaIncumplida("El estado del interés debe ser Nuevo, Contactado o Descartado.")


def mismo_texto(a: str | None, b: str | None) -> bool:
    """Para reconocer a la misma persona en dos lugares: sin mayúsculas, tildes ni
    espacios de más («ana  pérez» es «Ana Pérez»)."""
    def clave(texto: str | None) -> str:
        return " ".join(sin_tildes(texto or "").split())
    return clave(a) == clave(b)
