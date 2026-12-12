"""Casos de uso de los archivos: subir, reemplazar, retirar y ver; y el QR de pago.

Permisos (como en las etapas 4 y 5):
- los archivos de una convocatoria (brochure, afiche, documentos informativos) se
  gestionan con `editar_programa` **sobre su programa**: también la responsable académica;
- los institucionales (guía de titulación, plantillas y el QR de pago) valen para todos
  los programas: solo el coordinador (`gestionar_configuracion`).

Reglas de la sección 5 del plan: un archivo nunca se borra, se **retira** (el chat deja de
ofrecerlo) y el físico se conserva. Reemplazar = el nuevo ocupa el lugar del anterior
(también en los requisitos y medios de pago que lo usaban) y el anterior queda retirado.

El disco y la base no comparten transacción: el archivo se escribe antes de confirmar y,
si algo falla antes de que la base lo confirme, se borra (`_archivo_en_disco`). Así no
queda una fila sin archivo ni, salvo una caída del proceso, un archivo sin fila.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from app.aplicacion.panel.puertos import (
    AlmacenArchivos,
    ArchivoGuardado,
    Convocatoria,
    EnlaceRegistrado,
    NuevaUnidadArchivos,
    UnidadDeTrabajoArchivos,
)
from app.dominio.archivos import (
    TAMANO_MAXIMO_POR_DEFECTO,
    TIPOS,
    TIPOS_DE_CONVOCATORIA,
    TIPOS_INSTITUCIONALES,
    ArchivoValidado,
    validar_archivo,
)
from app.dominio.errores import NoEncontrado, ReglaIncumplida
from app.dominio.seguridad import Usuario

CONFIGURACION = "gestionar_configuracion"
EDITAR_PROGRAMA = "editar_programa"


@dataclass(frozen=True)
class ArchivoSubido:
    """Lo que llega del formulario: el título que escribió la persona, el nombre del
    archivo en su computadora y el contenido (ya cortado al tamaño máximo + 1 byte)."""

    titulo: str | None
    nombre: str | None
    contenido: bytes


@dataclass(frozen=True)
class PaginaArchivosConvocatoria:
    convocatoria: Convocatoria
    vigentes: list[ArchivoGuardado]
    retirados: list[ArchivoGuardado]
    grupo: EnlaceRegistrado | None  # grupo de WhatsApp de estudiantes (opcional)


@dataclass(frozen=True)
class PaginaArchivosInstitucionales:
    vigentes: list[ArchivoGuardado]
    retirados: list[ArchivoGuardado]
    # Plantilla → documentos (requisitos) con los que el chat la adjunta.
    usos: dict[int, list[str]]


class _Subidas:
    """Lo común a quien sube archivos: validar, escribir en disco y registrar."""

    def __init__(self, nueva_unidad: NuevaUnidadArchivos, almacen: AlmacenArchivos,
                 tamano_maximo: int = TAMANO_MAXIMO_POR_DEFECTO):
        self.nueva_unidad = nueva_unidad
        self.almacen = almacen
        self.tamano_maximo = tamano_maximo

    def _validar(self, tipo: str, subido: ArchivoSubido) -> ArchivoValidado:
        return validar_archivo(tipo, subido.titulo, subido.nombre, subido.contenido, self.tamano_maximo)

    @contextmanager
    def _archivo_en_disco(self, archivo: ArchivoValidado, convocatoria_id: int | None) -> Iterator[str]:
        """Escribe el archivo y entrega su ruta. Si el bloque falla (la base rechaza la
        fila, o no se llega a confirmar), lo borra."""
        carpeta = f"convocatorias/{convocatoria_id}" if convocatoria_id else f"institucionales/{archivo.tipo}"
        ruta = self.almacen.guardar(carpeta, archivo.extension, archivo.contenido)
        try:
            yield ruta
        except BaseException:
            self.almacen.descartar(ruta)
            raise

    @contextmanager
    def _registrar(self, unidad: UnidadDeTrabajoArchivos, convocatoria_id: int | None,
                   archivo: ArchivoValidado) -> Iterator[int]:
        """Registra el archivo y entrega su id; el llamador confirma dentro del bloque
        `with`, así un error antes de confirmar también borra el archivo recién escrito.

        Si ese mismo contenido ya se subió en ese lugar y está retirado (misma huella
        SHA-256; _exigir_contenido_nuevo ya descartó que esté publicado), no se guarda una
        copia: vuelve a publicarse con el título nuevo."""
        existente = unidad.archivos.buscar_por_hash(convocatoria_id, archivo.hash_sha256)
        if existente is not None:
            unidad.archivos.reactivar(existente.id, archivo.titulo)
            yield existente.id
            return
        with self._archivo_en_disco(archivo, convocatoria_id) as ruta:
            yield unidad.archivos.crear(convocatoria_id, archivo, ruta)


def _exigir_contenido_nuevo(unidad: UnidadDeTrabajoArchivos, convocatoria_id: int | None,
                            archivo: ArchivoValidado) -> None:
    """Antes de retirar nada: el mismo contenido no puede estar ya publicado en ese lugar, ni
    registrado con otro tipo (la huella es única por lugar: UNIQUE convocatoria_id, hash_sha256)."""
    existente = unidad.archivos.buscar_por_hash(convocatoria_id, archivo.hash_sha256)
    if existente is None:
        return
    if existente.tipo != archivo.tipo:
        raise ReglaIncumplida(f"Ese mismo archivo ya está registrado como "
                              f"«{TIPOS[existente.tipo].nombre}» («{existente.titulo}»).")
    if existente.vigente:
        raise ReglaIncumplida(f"Ese mismo archivo ya está publicado como «{existente.titulo}».")


def _retirar_vigentes_si_es_unico(unidad: UnidadDeTrabajoArchivos, convocatoria_id: int | None,
                                  archivo: ArchivoValidado) -> list[ArchivoGuardado]:
    """Un brochure, un afiche o la guía: el nuevo reemplaza al vigente."""
    if not TIPOS[archivo.tipo].unico:
        return []
    anteriores = unidad.archivos.vigentes(convocatoria_id, archivo.tipo)
    for anterior in anteriores:
        unidad.archivos.retirar(anterior.id)
    return anteriores


class ServiciosArchivos(_Subidas):
    # --- Archivos de una convocatoria --------------------------------------------------------------

    def de_convocatoria(self, actor: Usuario, convocatoria_id: int) -> PaginaArchivosConvocatoria:
        with self.nueva_unidad() as unidad:
            convocatoria = _convocatoria(unidad, actor, convocatoria_id)
            archivos = unidad.archivos.listar(convocatoria_id)
            grupo = unidad.enlaces_web.vigente(convocatoria_id, "grupo_estudiantes")
        return PaginaArchivosConvocatoria(convocatoria, [a for a in archivos if a.vigente],
                                          [a for a in archivos if not a.vigente], grupo)

    def subir_a_convocatoria(self, actor: Usuario, convocatoria_id: int, tipo: str, subido: ArchivoSubido) -> int:
        actor.exigir_permiso(EDITAR_PROGRAMA)
        if tipo not in TIPOS_DE_CONVOCATORIA:
            raise ReglaIncumplida("Elige el tipo de archivo de la lista.")
        archivo = self._validar(tipo, subido)
        with self.nueva_unidad() as unidad:
            _convocatoria(unidad, actor, convocatoria_id)
            _exigir_contenido_nuevo(unidad, convocatoria_id, archivo)
            _retirar_vigentes_si_es_unico(unidad, convocatoria_id, archivo)
            with self._registrar(unidad, convocatoria_id, archivo) as archivo_id:
                unidad.confirmar()
        return archivo_id

    # --- Archivos institucionales ------------------------------------------------------------------

    def institucionales(self, actor: Usuario) -> PaginaArchivosInstitucionales:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            # El QR se muestra en «Medios de pago», con su medio.
            archivos = [a for a in unidad.archivos.listar(None) if a.tipo in TIPOS_INSTITUCIONALES]
            usos = {a.id: unidad.archivos.requisitos_que_usan(a.id) for a in archivos if a.tipo == "plantilla"}
        return PaginaArchivosInstitucionales([a for a in archivos if a.vigente],
                                             [a for a in archivos if not a.vigente], usos)

    def subir_institucional(self, actor: Usuario, tipo: str, subido: ArchivoSubido) -> int:
        actor.exigir_permiso(CONFIGURACION)
        if tipo not in TIPOS_INSTITUCIONALES:
            raise ReglaIncumplida("Elige el tipo de archivo de la lista.")
        archivo = self._validar(tipo, subido)
        with self.nueva_unidad() as unidad:
            _exigir_contenido_nuevo(unidad, None, archivo)
            _retirar_vigentes_si_es_unico(unidad, None, archivo)
            with self._registrar(unidad, None, archivo) as archivo_id:
                unidad.confirmar()
        return archivo_id

    # --- Cualquier archivo -------------------------------------------------------------------------

    def archivo(self, actor: Usuario, archivo_id: int) -> ArchivoGuardado:
        with self.nueva_unidad() as unidad:
            return _archivo(unidad, actor, archivo_id)

    def ver(self, actor: Usuario, archivo_id: int) -> tuple[ArchivoGuardado, bytes]:
        """Para revisarlo desde el panel, también si está retirado."""
        archivo = self.archivo(actor, archivo_id)
        contenido = self.almacen.leer(archivo.ruta)
        if contenido is None:
            raise NoEncontrado("El archivo ya no está en el almacenamiento del servidor.")
        return archivo, contenido

    def reemplazar(self, actor: Usuario, archivo_id: int, subido: ArchivoSubido) -> ArchivoGuardado:
        """El nuevo ocupa el lugar del anterior. Devuelve el anterior, para el aviso."""
        with self.nueva_unidad() as unidad:
            anterior = _archivo(unidad, actor, archivo_id)
            if not anterior.vigente:
                raise ReglaIncumplida("Ese archivo ya está retirado: sube uno nuevo.")
            archivo = self._validar(anterior.tipo, subido)
            _exigir_contenido_nuevo(unidad, anterior.convocatoria_id, archivo)
            unidad.archivos.retirar(anterior.id)
            with self._registrar(unidad, anterior.convocatoria_id, archivo) as nuevo_id:
                unidad.archivos.trasladar_referencias(anterior.id, nuevo_id)
                unidad.confirmar()
        return anterior

    def retirar(self, actor: Usuario, archivo_id: int) -> tuple[ArchivoGuardado, list[str]]:
        """El chat deja de ofrecerlo. Devuelve el archivo y los requisitos que lo adjuntaban."""
        with self.nueva_unidad() as unidad:
            archivo = _archivo(unidad, actor, archivo_id)
            if not archivo.vigente:
                raise ReglaIncumplida("Ese archivo ya está retirado.")
            if unidad.archivos.medios_que_usan(archivo_id):
                raise ReglaIncumplida("Este QR es de un medio de pago: reemplázalo, o elimina el medio, "
                                      "desde «Medios de pago».")
            requisitos = unidad.archivos.requisitos_que_usan(archivo_id)
            unidad.archivos.retirar(archivo_id)
            unidad.confirmar()
        return archivo, requisitos


class ServiciosQrPago(_Subidas):
    """El QR de pago es un medio de pago institucional cuya imagen es un archivo."""

    def registrar(self, actor: Usuario, subido: ArchivoSubido) -> int:
        """Registra el medio de pago, habilitado: el chat ya envía la imagen."""
        actor.exigir_permiso(CONFIGURACION)
        archivo = self._validar("qr_pago", subido)
        with self.nueva_unidad() as unidad:
            _exigir_contenido_nuevo(unidad, None, archivo)
            with self._registrar(unidad, None, archivo) as archivo_id:
                medio_id = unidad.medios.crear_qr(archivo_id)
                unidad.confirmar()
        return medio_id

    def eliminar(self, actor: Usuario, medio_id: int) -> None:
        """Borra el medio de pago; su imagen queda como archivo retirado (sección 5 del plan)."""
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            medio = unidad.medios.buscar(medio_id)
            if medio is None:
                raise NoEncontrado("El medio de pago no existe.")
            if medio.tipo != "qr" or medio.archivo_id is None:
                raise ReglaIncumplida("Este medio de pago es una cuenta bancaria.")
            unidad.medios.eliminar(medio_id)
            if not unidad.archivos.medios_que_usan(medio.archivo_id):
                unidad.archivos.retirar(medio.archivo_id)
            unidad.confirmar()


# --- Pasos con nombre propio ------------------------------------------------------------------------


def _convocatoria(unidad: UnidadDeTrabajoArchivos, actor: Usuario, convocatoria_id: int) -> Convocatoria:
    actor.exigir_permiso(EDITAR_PROGRAMA)
    convocatoria = unidad.convocatorias.buscar(convocatoria_id)
    if convocatoria is None:
        raise NoEncontrado("La convocatoria no existe o no está a tu cargo.")
    actor.exigir_permiso_sobre(EDITAR_PROGRAMA, convocatoria.programa_id)
    return convocatoria


def _archivo(unidad: UnidadDeTrabajoArchivos, actor: Usuario, archivo_id: int) -> ArchivoGuardado:
    """El archivo, si la persona puede gestionarlo. Uno de una convocatoria fuera de su
    alcance responde como si no existiera."""
    archivo = unidad.archivos.buscar(archivo_id)
    if archivo is None:
        actor.exigir_permiso(EDITAR_PROGRAMA)  # sin ningún permiso de archivos: 403, no 404
        raise NoEncontrado("El archivo no existe o no está a tu cargo.")
    if archivo.convocatoria_id is None:
        actor.exigir_permiso(CONFIGURACION)
    else:
        try:
            _convocatoria(unidad, actor, archivo.convocatoria_id)
        except NoEncontrado:
            raise NoEncontrado("El archivo no existe o no está a tu cargo.") from None
    return archivo
