"""Reglas de las convocatorias que se gestionan desde el panel.

- Los datos que se escriben en el formulario y cómo se validan.
- La máquina de estados de la oferta: a qué estado se puede pasar desde cada uno.
- Qué le falta a una convocatoria para pasar a un estado (la lista que muestra el panel).

Python puro: se prueba sin base de datos (tests/test_convocatorias_dominio.py). La
base repite las reglas esenciales como última barrera (CHECK y disparadores).
"""

from dataclasses import dataclass, replace
from datetime import date

from app.dominio.errores import ReglaIncumplida
from app.dominio.oferta import EstadoOferta

# El chat dice «La modalidad es {modalidad}.»: se guarda en minúsculas.
MODALIDADES = ("presencial", "virtual", "híbrida")

NOMBRES_ESTADO: dict[EstadoOferta, str] = {
    "borrador": "Borrador",
    "programada": "Programada (próximamente)",
    "inscripciones_abiertas": "Inscripciones abiertas",
    "inscripciones_cerradas": "Inscripciones cerradas",
    "en_curso": "En curso",
    "finalizada": "Finalizada",
    "cancelada": "Cancelada",
}

# A dónde se puede ir desde cada estado. Un borrador no se cancela: se elimina.
# Las inscripciones cerradas se pueden reabrir (por ejemplo, si se amplía el plazo).
# Finalizada y cancelada son estados finales.
TRANSICIONES: dict[EstadoOferta, tuple[EstadoOferta, ...]] = {
    "borrador": ("programada", "inscripciones_abiertas"),
    "programada": ("inscripciones_abiertas", "cancelada"),
    "inscripciones_abiertas": ("inscripciones_cerradas", "en_curso", "cancelada"),
    "inscripciones_cerradas": ("inscripciones_abiertas", "en_curso", "cancelada"),
    "en_curso": ("finalizada", "cancelada"),
    "finalizada": (),
    "cancelada": (),
}

LONGITUD_MAXIMA_TEXTO_CORTO = 200
LONGITUD_MAXIMA_TEXTO_LARGO = 4000


def _texto(valor: str | None, campo: str, maximo: int = LONGITUD_MAXIMA_TEXTO_LARGO) -> str | None:
    """Quita espacios sobrantes; un texto vacío se guarda como «sin dato» (NULL)."""
    if valor is None:
        return None
    limpio = valor.strip()
    if len(limpio) > maximo:
        raise ReglaIncumplida(f"«{campo}» admite hasta {maximo} caracteres.")
    return limpio or None


@dataclass(frozen=True)
class DatosConvocatoria:
    """Lo que se escribe en el formulario de una convocatoria."""

    numero_version: int | None
    sede: str | None
    modalidad: str | None = None
    descripcion_modalidad: str | None = None
    publico_objetivo: str | None = None
    fecha_inicio: date | None = None
    fecha_fin: date | None = None
    horario: str | None = None
    objetivo: str | None = None
    perfil_egreso: str | None = None
    horas_academicas: int | None = None
    duracion: str | None = None

    def validados(self) -> "DatosConvocatoria":
        if self.numero_version is None or self.numero_version < 1:
            raise ReglaIncumplida("El número de versión debe ser un entero mayor que cero.")
        sede = _texto(self.sede, "Sede", LONGITUD_MAXIMA_TEXTO_CORTO)
        if sede is None:
            raise ReglaIncumplida("Escribe la sede (por ejemplo, Cochabamba).")
        modalidad = _texto(self.modalidad, "Modalidad", LONGITUD_MAXIMA_TEXTO_CORTO)
        if modalidad is not None:
            modalidad = modalidad.lower()
            if modalidad not in MODALIDADES:
                raise ReglaIncumplida("Elige una modalidad de la lista.")
        if self.fecha_inicio and self.fecha_fin and self.fecha_fin < self.fecha_inicio:
            raise ReglaIncumplida("La fecha de conclusión no puede ser anterior a la de inicio.")
        if self.horas_academicas is not None and self.horas_academicas < 1:
            raise ReglaIncumplida("Las horas académicas deben ser un entero mayor que cero.")
        return replace(
            self,
            sede=sede,
            modalidad=modalidad,
            descripcion_modalidad=_texto(self.descripcion_modalidad, "Descripción de la modalidad"),
            publico_objetivo=_texto(self.publico_objetivo, "Dirigido a"),
            horario=_texto(self.horario, "Horario", LONGITUD_MAXIMA_TEXTO_CORTO),
            objetivo=_texto(self.objetivo, "Objetivo"),
            perfil_egreso=_texto(self.perfil_egreso, "Perfil de egreso"),
            duracion=_texto(self.duracion, "Duración", LONGITUD_MAXIMA_TEXTO_CORTO),
        )


@dataclass(frozen=True)
class EstadoActual:
    """Lo que hace falta saber de una convocatoria para decidir si cambia de estado."""

    estado: EstadoOferta
    datos: DatosConvocatoria
    tiene_plan_de_pago: bool
    cantidad_modulos: int


def faltantes(convocatoria: EstadoActual, destino: EstadoOferta) -> list[str]:
    """Lo que le falta a la convocatoria para pasar a `destino`, en palabras del panel.

    - Para ser pública (próximamente), el chat necesita describir el programa:
      objetivo y modalidad.
    - Para abrir inscripciones, además, lo que el chat responde a quien se quiere
      inscribir: fechas, horario, plan de pago y contenido académico. El enlace del
      grupo de WhatsApp no está en la lista: es opcional, lo carga cada coordinación si
      quiere (decisión del 12/12/2026, que revierte la del 11/12/2026).
    """
    datos = convocatoria.datos
    lista: list[str] = []
    if destino in ("programada", "inscripciones_abiertas"):
        if not datos.objetivo:
            lista.append("el objetivo del programa")
        if not datos.modalidad:
            lista.append("la modalidad")
    if destino == "inscripciones_abiertas":
        if not datos.fecha_inicio:
            lista.append("la fecha de inicio")
        if not datos.fecha_fin:
            lista.append("la fecha de conclusión")
        if not datos.horario:
            lista.append("el horario")
        if not convocatoria.tiene_plan_de_pago:
            lista.append("el plan de pago")
        if convocatoria.cantidad_modulos == 0:
            lista.append("al menos un módulo en el contenido académico")
    return lista


def exigir_transicion(convocatoria: EstadoActual, destino: EstadoOferta) -> None:
    if destino not in TRANSICIONES[convocatoria.estado]:
        raise ReglaIncumplida(
            f"Una convocatoria en estado «{NOMBRES_ESTADO[convocatoria.estado]}» no puede pasar "
            f"a «{NOMBRES_ESTADO.get(destino, destino)}»."
        )
    lista = faltantes(convocatoria, destino)
    if lista:
        raise ReglaIncumplida(f"Para pasar a «{NOMBRES_ESTADO[destino]}» falta: {', '.join(lista)}.")


def exigir_version_editable(estado: EstadoOferta, version_anterior: int, version_nueva: int) -> None:
    """El número de versión identifica la convocatoria ante el público: una vez publicada,
    no cambia."""
    if version_nueva != version_anterior and estado != "borrador":
        raise ReglaIncumplida("El número de versión solo se puede cambiar mientras la convocatoria es borrador.")


# --- Programas ------------------------------------------------------------------------------

LONGITUD_MAXIMA_NOMBRE_PROGRAMA = 200


@dataclass(frozen=True)
class DatosPrograma:
    nombre: str
    tipo_programa_id: int | None
    carrera_id: int | None  # None: programa del departamento, sin carrera
    area: str | None = None

    def validados(self) -> "DatosPrograma":
        nombre = " ".join(self.nombre.split())
        if not nombre:
            raise ReglaIncumplida("Escribe el nombre del programa.")
        if len(nombre) > LONGITUD_MAXIMA_NOMBRE_PROGRAMA:
            raise ReglaIncumplida(f"El nombre admite hasta {LONGITUD_MAXIMA_NOMBRE_PROGRAMA} caracteres.")
        if self.tipo_programa_id is None:
            raise ReglaIncumplida("Elige el tipo de programa.")
        return replace(self, nombre=nombre, area=_texto(self.area, "Área", LONGITUD_MAXIMA_TEXTO_CORTO))
