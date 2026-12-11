"""Casos de uso de la información académica: el contenido de cada convocatoria
(módulos, su orden y sus docentes) y el registro de docentes.

- Los módulos son de una convocatoria: se exige el permiso **sobre su programa**, como
  en la etapa 2 (fuera del alcance responde «no existe»).
- Los docentes son un registro compartido: el mismo docente puede dictar en programas
  de varias carreras. Lo gestiona quien edita programas.
"""

from dataclasses import dataclass, replace
from typing import Literal

from app.aplicacion.panel.convocatorias import REQUISITO_AL_EDITAR, estado_actual
from app.aplicacion.panel.puertos import (
    Convocatoria,
    Docente,
    Modulo,
    NuevaUnidadAcademico,
    Persona,
    UnidadDeTrabajoAcademico,
)
from app.dominio.convocatorias import faltantes
from app.dominio.docencia import DatosDocente, DatosModulo
from app.dominio.errores import NoEncontrado, ReglaIncumplida
from app.dominio.seguridad import Usuario

PERMISO = "editar_programa"

Direccion = Literal["subir", "bajar"]


@dataclass(frozen=True)
class Contenido:
    """Lo que muestra la página del contenido académico de una convocatoria."""

    convocatoria: Convocatoria
    modulos: list[Modulo]
    tipos: list[tuple[int, str]]
    docentes: list[Persona]  # todos, para marcarlos en el formulario del módulo


class ServiciosAcademicos:
    def __init__(self, nueva_unidad: NuevaUnidadAcademico):
        self.nueva_unidad = nueva_unidad

    # --- Lectura ----------------------------------------------------------------------------

    def contenido(self, actor: Usuario, convocatoria_id: int) -> Contenido:
        with self.nueva_unidad() as unidad:
            convocatoria = _convocatoria(unidad, actor, convocatoria_id)
            return _contenido(unidad, convocatoria)

    def modulo(self, actor: Usuario, modulo_id: int) -> tuple[Contenido, Modulo]:
        with self.nueva_unidad() as unidad:
            modulo, convocatoria = _modulo(unidad, actor, modulo_id)
            return _contenido(unidad, convocatoria), modulo

    # --- Escritura ----------------------------------------------------------------------------

    def agregar(self, actor: Usuario, convocatoria_id: int, datos: DatosModulo) -> int:
        datos = datos.validados()
        with self.nueva_unidad() as unidad:
            _convocatoria(unidad, actor, convocatoria_id)
            _exigir_catalogos(unidad, datos)
            modulo_id = unidad.modulos.agregar(convocatoria_id, datos)
            unidad.confirmar()
        return modulo_id

    def editar(self, actor: Usuario, modulo_id: int, datos: DatosModulo) -> int:
        """Devuelve la convocatoria, para volver a su contenido."""
        datos = datos.validados()
        with self.nueva_unidad() as unidad:
            modulo, convocatoria = _modulo(unidad, actor, modulo_id)
            _exigir_catalogos(unidad, datos)
            unidad.modulos.actualizar(modulo_id, datos)
            unidad.confirmar()
        return convocatoria.id

    def mover(self, actor: Usuario, modulo_id: int, direccion: Direccion) -> int:
        """Sube o baja un lugar. En el primero (o el último) no hace nada."""
        with self.nueva_unidad() as unidad:
            modulo, convocatoria = _modulo(unidad, actor, modulo_id)
            modulos = unidad.modulos.listar(convocatoria.id)
            posicion = next(i for i, m in enumerate(modulos) if m.id == modulo_id)
            vecino = posicion - 1 if direccion == "subir" else posicion + 1
            if 0 <= vecino < len(modulos):
                unidad.modulos.intercambiar(modulo_id, modulos[vecino].id)
                unidad.confirmar()
        return convocatoria.id

    def eliminar(self, actor: Usuario, modulo_id: int) -> tuple[int, str]:
        """Devuelve la convocatoria y el nombre del módulo, para el aviso."""
        with self.nueva_unidad() as unidad:
            modulo, convocatoria = _modulo(unidad, actor, modulo_id)
            exigido = REQUISITO_AL_EDITAR.get(convocatoria.estado)
            if exigido:
                # Publicada, no puede quedar sin lo que el chat necesita en su estado
                # (con inscripciones abiertas, al menos un módulo).
                despues = replace(estado_actual(convocatoria), cantidad_modulos=convocatoria.cantidad_modulos - 1)
                if faltantes(despues, exigido):
                    raise ReglaIncumplida("Es el único módulo y la convocatoria tiene inscripciones abiertas: "
                                          "agrega otro antes de eliminar este.")
            unidad.modulos.eliminar(modulo_id)
            unidad.confirmar()
        return convocatoria.id, modulo.datos.nombre or ""


class ServiciosDocentes:
    def __init__(self, nueva_unidad: NuevaUnidadAcademico):
        self.nueva_unidad = nueva_unidad

    def listar(self, actor: Usuario, busqueda: str | None = None) -> list[Docente]:
        actor.exigir_permiso(PERMISO)
        busqueda = (busqueda or "").strip()[:100] or None
        with self.nueva_unidad() as unidad:
            return unidad.docentes.listar(busqueda)

    def ficha(self, actor: Usuario, docente_id: int) -> Docente:
        actor.exigir_permiso(PERMISO)
        with self.nueva_unidad() as unidad:
            return _docente(unidad, docente_id)

    def registrar(self, actor: Usuario, datos: DatosDocente) -> int:
        actor.exigir_permiso(PERMISO)
        datos = datos.validados()
        with self.nueva_unidad() as unidad:
            _exigir_nombre_libre(unidad, datos.nombre_completo)
            docente_id = unidad.docentes.crear(datos)
            unidad.confirmar()
        return docente_id

    def editar(self, actor: Usuario, docente_id: int, datos: DatosDocente) -> None:
        actor.exigir_permiso(PERMISO)
        datos = datos.validados()
        with self.nueva_unidad() as unidad:
            _docente(unidad, docente_id)
            _exigir_nombre_libre(unidad, datos.nombre_completo, docente_id)
            unidad.docentes.actualizar(docente_id, datos)
            unidad.confirmar()

    def eliminar(self, actor: Usuario, docente_id: int) -> str:
        """Solo si no dicta ningún módulo (sección 5 del plan): así ningún módulo pierde
        a su docente por error. Devuelve el nombre, para el aviso."""
        actor.exigir_permiso(PERMISO)
        with self.nueva_unidad() as unidad:
            docente = _docente(unidad, docente_id)
            if docente.modulos:
                raise ReglaIncumplida("Dicta en " + "; ".join(docente.modulos) +
                                      ". Quítalo primero de esos módulos.")
            unidad.docentes.eliminar(docente_id)
            unidad.confirmar()
        return docente.datos.nombre_completo or ""


# --- Pasos con nombre propio ----------------------------------------------------------------------


def _convocatoria(unidad: UnidadDeTrabajoAcademico, actor: Usuario, convocatoria_id: int) -> Convocatoria:
    actor.exigir_permiso(PERMISO)
    convocatoria = unidad.convocatorias.buscar(convocatoria_id)
    if convocatoria is None:
        raise NoEncontrado("La convocatoria no existe o no está a tu cargo.")
    actor.exigir_permiso_sobre(PERMISO, convocatoria.programa_id)
    return convocatoria


def _modulo(unidad: UnidadDeTrabajoAcademico, actor: Usuario, modulo_id: int) -> tuple[Modulo, Convocatoria]:
    """El módulo y su convocatoria; fuera del alcance, como si no existiera."""
    actor.exigir_permiso(PERMISO)
    modulo = unidad.modulos.buscar(modulo_id)
    if modulo is None:
        raise NoEncontrado("El módulo no existe o no está a tu cargo.")
    return modulo, _convocatoria(unidad, actor, modulo.convocatoria_id)


def _contenido(unidad: UnidadDeTrabajoAcademico, convocatoria: Convocatoria) -> Contenido:
    docentes = [Persona(d.id, d.datos.nombre_completo or "") for d in unidad.docentes.listar(None)]
    return Contenido(convocatoria, unidad.modulos.listar(convocatoria.id), unidad.modulos.tipos(), docentes)


def _exigir_catalogos(unidad: UnidadDeTrabajoAcademico, datos: DatosModulo) -> None:
    if datos.tipo_id not in {clave for clave, _ in unidad.modulos.tipos()}:
        raise ReglaIncumplida("Elige un tipo de contenido de la lista.")
    if set(datos.docentes) - unidad.docentes.existentes(datos.docentes):
        raise ReglaIncumplida("Uno de los docentes marcados ya no existe. Vuelve a cargar la página.")


def _docente(unidad: UnidadDeTrabajoAcademico, docente_id: int) -> Docente:
    docente = unidad.docentes.buscar(docente_id)
    if docente is None:
        raise NoEncontrado("El docente no existe.")
    return docente


def _exigir_nombre_libre(unidad: UnidadDeTrabajoAcademico, nombre: str | None, salvo_id: int | None = None) -> None:
    if nombre and unidad.docentes.existe_nombre(nombre, salvo_id):
        raise ReglaIncumplida("Ya hay un docente con ese nombre. Búscalo en la lista en lugar de registrarlo otra vez.")
