"""Casos de uso de pagos y descuentos.

- El plan de pago es de una convocatoria: se exige el permiso **sobre su programa**
  (editar_programa), como en las etapas 2 y 3.
- Las cuentas bancarias y los descuentos son institucionales (valen para todos los
  programas): los gestiona el coordinador (gestionar_configuracion).
"""

from dataclasses import replace

from app.aplicacion.panel.convocatorias import REQUISITO_AL_EDITAR, estado_actual
from app.aplicacion.panel.puertos import (
    Convocatoria,
    DescuentoGuardado,
    MedioDePago,
    NuevaUnidadPagos,
    Perfil,
    UnidadDeTrabajoPagos,
)
from app.dominio.convocatorias import faltantes
from app.dominio.errores import NoEncontrado, ReglaIncumplida
from app.dominio.pagos import CuentaBancaria, Descuento, PlanDePago
from app.dominio.seguridad import Usuario

CONFIGURACION = "gestionar_configuracion"


class ServiciosPlanes:
    def __init__(self, nueva_unidad: NuevaUnidadPagos):
        self.nueva_unidad = nueva_unidad

    def plan(self, actor: Usuario, convocatoria_id: int) -> tuple[Convocatoria, PlanDePago | None]:
        with self.nueva_unidad() as unidad:
            convocatoria = _convocatoria(unidad, actor, convocatoria_id)
            return convocatoria, unidad.planes.buscar(convocatoria_id)

    def guardar(self, actor: Usuario, convocatoria_id: int, plan: PlanDePago) -> None:
        plan = plan.validado()
        with self.nueva_unidad() as unidad:
            _convocatoria(unidad, actor, convocatoria_id)
            unidad.planes.guardar(convocatoria_id, plan)
            unidad.confirmar()

    def eliminar(self, actor: Usuario, convocatoria_id: int) -> None:
        with self.nueva_unidad() as unidad:
            convocatoria = _convocatoria(unidad, actor, convocatoria_id)
            exigido = REQUISITO_AL_EDITAR.get(convocatoria.estado)
            if exigido and faltantes(replace(estado_actual(convocatoria), tiene_plan_de_pago=False), exigido):
                raise ReglaIncumplida("Con inscripciones abiertas la convocatoria necesita su plan de pago: "
                                      "corrígelo en lugar de eliminarlo.")
            unidad.planes.eliminar(convocatoria_id)
            unidad.confirmar()


class ServiciosMediosPago:
    def __init__(self, nueva_unidad: NuevaUnidadPagos):
        self.nueva_unidad = nueva_unidad

    def listar(self, actor: Usuario) -> list[MedioDePago]:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            return unidad.medios.listar()

    def cuenta(self, actor: Usuario, medio_id: int) -> MedioDePago:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            return _cuenta(unidad, medio_id)

    def registrar(self, actor: Usuario, cuenta: CuentaBancaria) -> int:
        actor.exigir_permiso(CONFIGURACION)
        cuenta = cuenta.validada()
        with self.nueva_unidad() as unidad:
            medio_id = unidad.medios.crear_cuenta(cuenta)
            unidad.confirmar()
        return medio_id

    def editar(self, actor: Usuario, medio_id: int, cuenta: CuentaBancaria) -> None:
        actor.exigir_permiso(CONFIGURACION)
        cuenta = cuenta.validada()
        with self.nueva_unidad() as unidad:
            _cuenta(unidad, medio_id)
            unidad.medios.actualizar_cuenta(medio_id, cuenta)
            unidad.confirmar()

    def habilitar(self, actor: Usuario, medio_id: int, habilitado: bool) -> None:
        """Deshabilitada, el chat deja de ofrecerla sin perder sus datos."""
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            _medio(unidad, medio_id)
            unidad.medios.habilitar(medio_id, habilitado)
            unidad.confirmar()

    def eliminar(self, actor: Usuario, medio_id: int) -> None:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            _cuenta(unidad, medio_id)
            unidad.medios.eliminar(medio_id)
            unidad.confirmar()


class ServiciosDescuentos:
    def __init__(self, nueva_unidad: NuevaUnidadPagos):
        self.nueva_unidad = nueva_unidad

    def listar(self, actor: Usuario) -> tuple[list[DescuentoGuardado], list[Perfil]]:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            return unidad.descuentos.listar(), unidad.descuentos.perfiles()

    def descuento(self, actor: Usuario, descuento_id: int) -> tuple[DescuentoGuardado, list[Perfil]]:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            return _descuento(unidad, descuento_id), unidad.descuentos.perfiles()

    def registrar(self, actor: Usuario, descuento: Descuento) -> int:
        actor.exigir_permiso(CONFIGURACION)
        descuento = descuento.validado()
        with self.nueva_unidad() as unidad:
            _exigir_valido(unidad, descuento, anterior=None)
            descuento_id = unidad.descuentos.crear(descuento)
            unidad.confirmar()
        return descuento_id

    def editar(self, actor: Usuario, descuento_id: int, descuento: Descuento) -> None:
        actor.exigir_permiso(CONFIGURACION)
        descuento = descuento.validado()
        with self.nueva_unidad() as unidad:
            anterior = _descuento(unidad, descuento_id)
            _exigir_valido(unidad, descuento, anterior)
            unidad.descuentos.actualizar(descuento_id, descuento)
            unidad.confirmar()

    def eliminar(self, actor: Usuario, descuento_id: int) -> str:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            descuento = _descuento(unidad, descuento_id)
            unidad.descuentos.eliminar(descuento_id)
            unidad.confirmar()
        return descuento.datos.nombre or ""


# --- Pasos con nombre propio ----------------------------------------------------------------------


def _convocatoria(unidad: UnidadDeTrabajoPagos, actor: Usuario, convocatoria_id: int) -> Convocatoria:
    actor.exigir_permiso("editar_programa")
    convocatoria = unidad.convocatorias.buscar(convocatoria_id)
    if convocatoria is None:
        raise NoEncontrado("La convocatoria no existe o no está a tu cargo.")
    actor.exigir_permiso_sobre("editar_programa", convocatoria.programa_id)
    return convocatoria


def _medio(unidad: UnidadDeTrabajoPagos, medio_id: int) -> MedioDePago:
    medio = unidad.medios.buscar(medio_id)
    if medio is None:
        raise NoEncontrado("El medio de pago no existe.")
    return medio


def _cuenta(unidad: UnidadDeTrabajoPagos, medio_id: int) -> MedioDePago:
    medio = _medio(unidad, medio_id)
    if medio.tipo != "cuenta_bancaria":
        # El QR es una imagen: se reemplaza o se elimina con sus propias operaciones
        # (aplicacion/panel/archivos.py, ServiciosQrPago, etapa 6).
        raise ReglaIncumplida("Este medio de pago es un QR: se reemplaza o se elimina con sus botones "
                              "en «Medios de pago».")
    return medio


def _descuento(unidad: UnidadDeTrabajoPagos, descuento_id: int) -> DescuentoGuardado:
    descuento = unidad.descuentos.buscar(descuento_id)
    if descuento is None:
        raise NoEncontrado("El descuento no existe.")
    return descuento


def _exigir_valido(unidad: UnidadDeTrabajoPagos, descuento: Descuento, anterior: DescuentoGuardado | None) -> None:
    if unidad.descuentos.existe_nombre(descuento.nombre or "", anterior.id if anterior else None):
        raise ReglaIncumplida("Ya hay un descuento con ese nombre.")
    if descuento.perfil_id is None:
        return
    perfil = next((p for p in unidad.descuentos.perfiles() if p.id == descuento.perfil_id), None)
    # Un perfil desactivado puede quedarse en el descuento que ya lo tenía, pero no se asigna de nuevo.
    conserva = anterior is not None and anterior.datos.perfil_id == descuento.perfil_id
    if perfil is None or not (perfil.activo or conserva):
        raise ReglaIncumplida("Elige un perfil activo de la lista, o «Todas las personas».")
