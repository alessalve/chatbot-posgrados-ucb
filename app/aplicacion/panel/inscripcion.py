"""Casos de uso de la inscripción, la titulación, los perfiles de postulante y los
contactos institucionales.

Todo es configuración institucional (vale para todos los programas): lo gestiona el
coordinador (gestionar_configuracion), como las cuentas bancarias y los descuentos.

Dos reglas que el chat ya aplica y el panel muestra antes de guardar:
- «Gana el más específico»: si un tipo de programa tiene pasos (o requisitos) propios, el
  chat publica solo esos; si no, los generales.
- Quien se titula con un diplomado sigue los pasos de inscripción **y** los de titulación
  de su carrera, intercalados por el número de orden (dominio/inscripcion.py).
"""

from dataclasses import dataclass
from typing import Literal

from app.aplicacion.panel.puertos import (
    ContactoGuardado,
    NuevaUnidadInscripcion,
    PasoGuardado,
    PerfilGuardado,
    RepositorioPasos,
    RequisitoGuardado,
    UnidadDeTrabajoInscripcion,
)
from app.dominio.errores import NoEncontrado, ReglaIncumplida
from app.dominio.inscripcion import PERFIL_TITULACION, PasoProcedimiento, pasos_del_perfil
from app.dominio.procedimientos import (
    MARCADORES_INSCRIPCION,
    MARCADORES_TITULACION,
    DatosContacto,
    DatosPaso,
    DatosPerfil,
    DatosRequisito,
    codigo_de_perfil,
)
from app.dominio.seguridad import Usuario

CONFIGURACION = "gestionar_configuracion"
GENERALES = "Todos los tipos de programa"

Direccion = Literal["subir", "bajar"]


# --- Pasos y requisitos de inscripción ------------------------------------------------------------


@dataclass(frozen=True)
class PaginaInscripcion:
    tipos: list[tuple[int, str]]
    tipo_id: int | None  # None: los generales
    alcance: str  # «Todos los tipos de programa», «Diplomado»…
    pasos: list[PasoGuardado]
    requisitos: list[RequisitoGuardado]
    # Este tipo no tiene propios: el chat publica los generales.
    usa_pasos_generales: bool
    usa_requisitos_generales: bool


class ServiciosInscripcion:
    def __init__(self, nueva_unidad: NuevaUnidadInscripcion):
        self.nueva_unidad = nueva_unidad

    def pagina(self, actor: Usuario, tipo_id: int | None) -> PaginaInscripcion:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            tipos = unidad.catalogos.tipos_programa()
            alcance = _alcance(tipos, tipo_id)
            pasos = unidad.pasos_inscripcion.listar(tipo_id)
            requisitos = unidad.requisitos.listar(tipo_id)
            generales = tipo_id is not None
            return PaginaInscripcion(tipos, tipo_id, alcance, pasos, requisitos,
                                     generales and not pasos, generales and not requisitos)

    def paso(self, actor: Usuario, paso_id: int) -> tuple[PasoGuardado, str]:
        """El paso y el nombre de su alcance."""
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            paso = _paso(unidad.pasos_inscripcion, paso_id)
            return paso, _alcance(unidad.catalogos.tipos_programa(), paso.alcance)

    def nombre_alcance(self, actor: Usuario, tipo_id: int | None) -> str:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            return _alcance(unidad.catalogos.tipos_programa(), tipo_id)

    def agregar_paso(self, actor: Usuario, tipo_id: int | None, datos: DatosPaso) -> int:
        actor.exigir_permiso(CONFIGURACION)
        datos = datos.validados(MARCADORES_INSCRIPCION)
        with self.nueva_unidad() as unidad:
            _alcance(unidad.catalogos.tipos_programa(), tipo_id)
            _exigir_orden_libre(unidad.pasos_inscripcion, tipo_id, datos.orden, None)
            paso_id = unidad.pasos_inscripcion.crear(tipo_id, datos)
            unidad.confirmar()
        return paso_id

    def editar_paso(self, actor: Usuario, paso_id: int, datos: DatosPaso) -> int | None:
        """Devuelve el tipo de programa, para volver a su página."""
        actor.exigir_permiso(CONFIGURACION)
        datos = datos.validados(MARCADORES_INSCRIPCION)
        with self.nueva_unidad() as unidad:
            paso = _paso(unidad.pasos_inscripcion, paso_id)
            _exigir_orden_libre(unidad.pasos_inscripcion, paso.alcance, datos.orden, paso_id)
            unidad.pasos_inscripcion.actualizar(paso_id, datos)
            unidad.confirmar()
        return paso.alcance

    def eliminar_paso(self, actor: Usuario, paso_id: int) -> int | None:
        """Los demás conservan su número: se intercalan con los de titulación por él."""
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            paso = _paso(unidad.pasos_inscripcion, paso_id)
            unidad.pasos_inscripcion.eliminar(paso_id)
            unidad.confirmar()
        return paso.alcance

    def plantillas(self, actor: Usuario) -> list[tuple[int, str]]:
        """Las plantillas vigentes que se pueden ligar a un requisito (etapa 6)."""
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            return unidad.catalogos.plantillas()

    def requisito(self, actor: Usuario, requisito_id: int) -> tuple[RequisitoGuardado, str]:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            requisito = _requisito(unidad, requisito_id)
            return requisito, _alcance(unidad.catalogos.tipos_programa(), requisito.tipo_programa_id)

    def agregar_requisito(self, actor: Usuario, tipo_id: int | None, datos: DatosRequisito) -> int:
        actor.exigir_permiso(CONFIGURACION)
        datos = datos.validados()
        with self.nueva_unidad() as unidad:
            _alcance(unidad.catalogos.tipos_programa(), tipo_id)
            _exigir_documento_nuevo(unidad, tipo_id, datos, None)
            _exigir_plantilla(unidad, datos, None)
            requisito_id = unidad.requisitos.crear(tipo_id, datos)
            unidad.confirmar()
        return requisito_id

    def editar_requisito(self, actor: Usuario, requisito_id: int, datos: DatosRequisito) -> int | None:
        actor.exigir_permiso(CONFIGURACION)
        datos = datos.validados()
        with self.nueva_unidad() as unidad:
            requisito = _requisito(unidad, requisito_id)
            _exigir_documento_nuevo(unidad, requisito.tipo_programa_id, datos, requisito_id)
            _exigir_plantilla(unidad, datos, requisito)
            unidad.requisitos.actualizar(requisito_id, datos)
            unidad.confirmar()
        return requisito.tipo_programa_id

    def eliminar_requisito(self, actor: Usuario, requisito_id: int) -> int | None:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            requisito = _requisito(unidad, requisito_id)
            unidad.requisitos.eliminar(requisito_id)
            unidad.confirmar()
        return requisito.tipo_programa_id


# --- Pasos de titulación vía diplomado, por carrera ------------------------------------------------


@dataclass(frozen=True)
class PasoDelRecorrido:
    origen: Literal["titulación", "inscripción"]
    paso: PasoGuardado


@dataclass(frozen=True)
class PaginaTitulacion:
    carreras: list[tuple[int, str]]
    carrera_id: int
    carrera: str
    pasos: list[PasoGuardado]
    # Lo que sigue quien se titula con un diplomado de esta carrera, como lo publica el chat.
    recorrido: list[PasoDelRecorrido]


class ServiciosTitulacion:
    def __init__(self, nueva_unidad: NuevaUnidadInscripcion):
        self.nueva_unidad = nueva_unidad

    def pagina(self, actor: Usuario, carrera_id: int | None) -> PaginaTitulacion:
        """Sin carrera elegida, la primera."""
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            carreras = unidad.catalogos.carreras()
            if carrera_id is None and carreras:
                carrera_id = carreras[0][0]
            carrera = _carrera(carreras, carrera_id)
            pasos = unidad.pasos_titulacion.listar(carrera_id)
            return PaginaTitulacion(carreras, carrera_id, carrera, pasos, _recorrido(unidad, pasos))

    def paso(self, actor: Usuario, paso_id: int) -> tuple[PasoGuardado, str]:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            paso = _paso(unidad.pasos_titulacion, paso_id)
            return paso, _carrera(unidad.catalogos.carreras(), paso.alcance)

    def nombre_carrera(self, actor: Usuario, carrera_id: int) -> str:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            return _carrera(unidad.catalogos.carreras(), carrera_id)

    def agregar(self, actor: Usuario, carrera_id: int, datos: DatosPaso) -> int:
        actor.exigir_permiso(CONFIGURACION)
        datos = datos.validados(MARCADORES_TITULACION)
        with self.nueva_unidad() as unidad:
            _carrera(unidad.catalogos.carreras(), carrera_id)
            _exigir_orden_libre(unidad.pasos_titulacion, carrera_id, datos.orden, None)
            paso_id = unidad.pasos_titulacion.crear(carrera_id, datos)
            unidad.confirmar()
        return paso_id

    def editar(self, actor: Usuario, paso_id: int, datos: DatosPaso) -> int:
        actor.exigir_permiso(CONFIGURACION)
        datos = datos.validados(MARCADORES_TITULACION)
        with self.nueva_unidad() as unidad:
            paso = _paso(unidad.pasos_titulacion, paso_id)
            _exigir_orden_libre(unidad.pasos_titulacion, paso.alcance, datos.orden, paso_id)
            unidad.pasos_titulacion.actualizar(paso_id, datos)
            unidad.confirmar()
        return paso.alcance

    def eliminar(self, actor: Usuario, paso_id: int) -> int:
        """Sin pasos, el chat deja de ofrecer la titulación vía diplomado en esa carrera."""
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            paso = _paso(unidad.pasos_titulacion, paso_id)
            unidad.pasos_titulacion.eliminar(paso_id)
            unidad.confirmar()
        return paso.alcance


# --- Perfiles de postulante ------------------------------------------------------------------------


class ServiciosPerfiles:
    def __init__(self, nueva_unidad: NuevaUnidadInscripcion):
        self.nueva_unidad = nueva_unidad

    def listar(self, actor: Usuario) -> list[PerfilGuardado]:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            return unidad.perfiles.listar()

    def perfil(self, actor: Usuario, perfil_id: int) -> PerfilGuardado:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            return _perfil(unidad, perfil_id)

    def registrar(self, actor: Usuario, datos: DatosPerfil) -> int:
        actor.exigir_permiso(CONFIGURACION)
        datos = datos.validados()
        codigo = codigo_de_perfil(datos.nombre or "")
        with self.nueva_unidad() as unidad:
            _exigir_nombre_libre(unidad, datos, None)
            if unidad.perfiles.existe_codigo(codigo):
                raise ReglaIncumplida("Ya hay un perfil con un nombre casi igual: cámbialo un poco.")
            perfil_id = unidad.perfiles.crear(codigo, datos)
            unidad.confirmar()
        return perfil_id

    def editar(self, actor: Usuario, perfil_id: int, datos: DatosPerfil) -> None:
        """Renombrar no cambia el código: lo guardado con este perfil sigue con él."""
        actor.exigir_permiso(CONFIGURACION)
        datos = datos.validados()
        with self.nueva_unidad() as unidad:
            _perfil(unidad, perfil_id)
            _exigir_nombre_libre(unidad, datos, perfil_id)
            unidad.perfiles.actualizar(perfil_id, datos)
            unidad.confirmar()

    def mover(self, actor: Usuario, perfil_id: int, direccion: Direccion) -> None:
        """Sube o baja un lugar en la lista que ofrece el chat. En un extremo no hace nada."""
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            _perfil(unidad, perfil_id)
            lista = unidad.perfiles.listar()
            posicion = next(i for i, p in enumerate(lista) if p.id == perfil_id)
            vecino = posicion - 1 if direccion == "subir" else posicion + 1
            if 0 <= vecino < len(lista):
                unidad.perfiles.intercambiar(perfil_id, lista[vecino].id)
                unidad.confirmar()

    def activar(self, actor: Usuario, perfil_id: int, activo: bool) -> str:
        """Desactivado, el chat no lo ofrece, no lo reconoce en un mensaje ni informa sus
        descuentos; lo ya guardado con él (conversaciones, inscripciones) se conserva."""
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            perfil = _perfil(unidad, perfil_id)
            activos = [p for p in unidad.perfiles.listar() if p.activo and p.id != perfil_id]
            if not activo and not activos:
                raise ReglaIncumplida("Debe quedar al menos un perfil activo: el chat pregunta con cuál "
                                      "se va a inscribir la persona.")
            unidad.perfiles.activar(perfil_id, activo)
            unidad.confirmar()
        return perfil.datos.nombre or ""


# --- Contactos institucionales ------------------------------------------------------------------


class ServiciosContactos:
    def __init__(self, nueva_unidad: NuevaUnidadInscripcion):
        self.nueva_unidad = nueva_unidad

    def listar(self, actor: Usuario) -> tuple[list[ContactoGuardado], list[tuple[int, str]]]:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            return unidad.contactos.listar(), unidad.contactos.temas()

    def contacto(self, actor: Usuario, contacto_id: int) -> tuple[ContactoGuardado, list[tuple[int, str]]]:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            return _contacto(unidad, contacto_id), unidad.contactos.temas()

    def registrar(self, actor: Usuario, datos: DatosContacto) -> int:
        actor.exigir_permiso(CONFIGURACION)
        datos = datos.validados()
        with self.nueva_unidad() as unidad:
            _exigir_tema(unidad, datos)
            contacto_id = unidad.contactos.crear(datos)
            unidad.confirmar()
        return contacto_id

    def editar(self, actor: Usuario, contacto_id: int, datos: DatosContacto) -> None:
        actor.exigir_permiso(CONFIGURACION)
        datos = datos.validados()
        with self.nueva_unidad() as unidad:
            _contacto(unidad, contacto_id)
            _exigir_tema(unidad, datos)
            unidad.contactos.actualizar(contacto_id, datos)
            unidad.confirmar()

    def eliminar(self, actor: Usuario, contacto_id: int) -> str:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            contacto = _contacto(unidad, contacto_id)
            unidad.contactos.eliminar(contacto_id)
            unidad.confirmar()
        return contacto.datos.nombre or ""


# --- Pasos con nombre propio ----------------------------------------------------------------------


def _alcance(tipos: list[tuple[int, str]], tipo_id: int | None) -> str:
    if tipo_id is None:
        return GENERALES
    nombre = dict(tipos).get(tipo_id)
    if nombre is None:
        raise NoEncontrado("El tipo de programa no existe.")
    return nombre


def _carrera(carreras: list[tuple[int, str]], carrera_id: int | None) -> str:
    nombre = dict(carreras).get(carrera_id) if carrera_id is not None else None
    if nombre is None:
        raise NoEncontrado("La carrera no existe.")
    return nombre


def _paso(repositorio: RepositorioPasos, paso_id: int) -> PasoGuardado:
    paso = repositorio.buscar(paso_id)
    if paso is None:
        raise NoEncontrado("El paso no existe.")
    return paso


def _exigir_orden_libre(repositorio: RepositorioPasos, alcance: int | None, orden: int | None,
                        salvo_id: int | None) -> None:
    if orden is not None and repositorio.existe_orden(alcance, orden, salvo_id):
        raise ReglaIncumplida(f"Ya hay un paso con el número {orden} en esta lista: elige otro número.")


def _requisito(unidad: UnidadDeTrabajoInscripcion, requisito_id: int) -> RequisitoGuardado:
    requisito = unidad.requisitos.buscar(requisito_id)
    if requisito is None:
        raise NoEncontrado("El requisito no existe.")
    return requisito


def _exigir_documento_nuevo(unidad: UnidadDeTrabajoInscripcion, tipo_id: int | None, datos: DatosRequisito,
                            salvo_id: int | None) -> None:
    if unidad.requisitos.existe_documento(tipo_id, datos.documento or "", salvo_id):
        raise ReglaIncumplida("Ese documento ya está en la lista.")


def _recorrido(unidad: UnidadDeTrabajoInscripcion, de_titulacion: list[PasoGuardado]) -> list[PasoDelRecorrido]:
    """Los pasos de inscripción de un diplomado (los propios o, si no tiene, los
    generales) intercalados con los de titulación, con la misma regla que el chat."""
    diplomado = unidad.catalogos.tipo_diplomado()
    de_inscripcion = (unidad.pasos_inscripcion.listar(diplomado) if diplomado is not None else []) \
        or unidad.pasos_inscripcion.listar(None)
    origen: dict[int, PasoDelRecorrido] = {}

    def como_paso(guardado: PasoGuardado, tipo: Literal["titulación", "inscripción"]) -> PasoProcedimiento:
        paso = PasoProcedimiento(guardado.datos.orden or 0, guardado.datos.instruccion or "")
        origen[id(paso)] = PasoDelRecorrido(tipo, guardado)
        return paso

    ordenados = pasos_del_perfil([como_paso(p, "inscripción") for p in de_inscripcion],
                                 [como_paso(p, "titulación") for p in de_titulacion], PERFIL_TITULACION)
    return [origen[id(paso)] for paso in ordenados]


def _exigir_plantilla(unidad: UnidadDeTrabajoInscripcion, datos: DatosRequisito,
                      anterior: RequisitoGuardado | None) -> None:
    """La plantilla de un requisito es una plantilla vigente. Si la que ya tenía se retiró,
    puede quedarse (el chat no la adjunta), pero no se liga de nuevo."""
    if datos.archivo_id is None:
        return
    conserva = anterior is not None and anterior.datos.archivo_id == datos.archivo_id
    if not conserva and datos.archivo_id not in dict(unidad.catalogos.plantillas()):
        raise ReglaIncumplida("Elige una plantilla vigente de la lista, o ninguna.")


def _perfil(unidad: UnidadDeTrabajoInscripcion, perfil_id: int) -> PerfilGuardado:
    perfil = unidad.perfiles.buscar(perfil_id)
    if perfil is None:
        raise NoEncontrado("El perfil no existe.")
    return perfil


def _exigir_nombre_libre(unidad: UnidadDeTrabajoInscripcion, datos: DatosPerfil, salvo_id: int | None) -> None:
    if unidad.perfiles.existe_nombre(datos.nombre or "", salvo_id):
        raise ReglaIncumplida("Ya hay un perfil con ese nombre.")


def _contacto(unidad: UnidadDeTrabajoInscripcion, contacto_id: int) -> ContactoGuardado:
    contacto = unidad.contactos.buscar(contacto_id)
    if contacto is None:
        raise NoEncontrado("El contacto no existe.")
    return contacto


def _exigir_tema(unidad: UnidadDeTrabajoInscripcion, datos: DatosContacto) -> None:
    if datos.tipo_id not in dict(unidad.contactos.temas()):
        raise ReglaIncumplida("Elige el tema del contacto de la lista.")
