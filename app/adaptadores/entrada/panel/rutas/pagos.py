"""Pagos y descuentos: el plan de pago de cada convocatoria, las cuentas bancarias
institucionales y los descuentos.

Igual que las demás rutas del panel: leen el formulario como texto, lo convierten a
los tipos del dominio y llaman al caso de uso.
"""

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Path, Request
from fastapi.responses import HTMLResponse, Response

from app.adaptadores.entrada.panel.rutas.convocatorias import entero
from app.adaptadores.entrada.panel.sesion import Autenticacion
from app.adaptadores.entrada.panel.vistas import Vistas
from app.aplicacion.formato import formatear_porcentaje
from app.aplicacion.panel.pagos import ServiciosDescuentos, ServiciosMediosPago, ServiciosPlanes
from app.dominio.convocatorias import NOMBRES_ESTADO
from app.dominio.errores import ReglaIncumplida
from app.dominio.pagos import (
    MONEDAS,
    TIPOS_CUENTA,
    CuentaBancaria,
    Descuento,
    PlanDePago,
    importe,
    mostrar_importe,
    porcentaje,
)
from app.dominio.seguridad import Usuario

Campo = Annotated[str, Form()]
Id = Annotated[int, Path(gt=0, lt=2**63)]


def como_texto(numero: Decimal | None) -> str:
    """4300.00 → «4300,00»: como lo escribiría una persona en Bolivia."""
    return "" if numero is None else f"{numero:.2f}".replace(".", ",")


# --- Formularios ----------------------------------------------------------------------------------


class FormularioPlan:
    def __init__(self, nombre: Campo = "", moneda: Campo = "BOB", monto_total: Campo = "", forma: Campo = "",
                 pago_inicial: Campo = "", cantidad_cuotas: Campo = "", monto_cuota: Campo = "",
                 requiere_pago_inicial: Campo = "", condiciones: Campo = ""):
        self.texto = {k: v for k, v in locals().items() if k != "self"}

    def plan(self) -> PlanDePago:
        t = self.texto
        cuotas = t["forma"] == "cuotas"  # «Solo el total»: se ignoran los campos de las cuotas
        return PlanDePago(
            importe(t["monto_total"], "Monto total"), t["nombre"], t["moneda"],
            importe(t["pago_inicial"], "Pago inicial") if cuotas else None,
            entero(t["cantidad_cuotas"], "Cantidad de cuotas") if cuotas else None,
            importe(t["monto_cuota"], "Monto de cada cuota") if cuotas else None,
            cuotas and t["requiere_pago_inicial"] == "si", t["condiciones"])


def texto_plan(plan: PlanDePago | None) -> dict[str, str]:
    if plan is None:
        return {"nombre": "Regular", "moneda": "BOB", "monto_total": "", "forma": "cuotas", "pago_inicial": "",
                "cantidad_cuotas": "", "monto_cuota": "", "requiere_pago_inicial": "", "condiciones": ""}
    return {"nombre": plan.nombre or "", "moneda": plan.moneda, "monto_total": como_texto(plan.monto_total),
            "forma": "cuotas" if plan.en_cuotas else "total", "pago_inicial": como_texto(plan.pago_inicial),
            "cantidad_cuotas": str(plan.cantidad_cuotas or ""), "monto_cuota": como_texto(plan.monto_cuota),
            "requiere_pago_inicial": "si" if plan.requiere_pago_inicial else "",
            "condiciones": plan.condiciones or ""}


class FormularioCuenta:
    def __init__(self, banco: Campo = "", tipo_cuenta: Campo = "", numero_cuenta: Campo = "", titular: Campo = "",
                 nit: Campo = ""):
        self.texto = {k: v for k, v in locals().items() if k != "self"}

    def cuenta(self) -> CuentaBancaria:
        return CuentaBancaria(**self.texto)


class FormularioDescuento:
    def __init__(self, nombre: Campo = "", porcentaje: Campo = "", perfil: Campo = "", descripcion: Campo = ""):
        self.texto = {k: v for k, v in locals().items() if k != "self"}

    def descuento(self) -> Descuento:
        t = self.texto
        return Descuento(t["nombre"], porcentaje(t["porcentaje"]), entero(t["perfil"], "Perfil"), t["descripcion"])


def texto_descuento(datos: Descuento | None) -> dict[str, str]:
    if datos is None:
        return {"nombre": "", "porcentaje": "", "perfil": "", "descripcion": ""}
    return {"nombre": datos.nombre or "", "porcentaje": f"{datos.porcentaje.normalize():f}".replace(".", ","),
            "perfil": str(datos.perfil_id or ""), "descripcion": datos.descripcion or ""}


def crear_router_pagos(vistas: Vistas, planes: ServiciosPlanes, medios: ServiciosMediosPago,
                       descuentos: ServiciosDescuentos, autenticacion: Autenticacion) -> APIRouter:
    router = APIRouter(prefix="/panel", include_in_schema=False)
    csrf = [Depends(vistas.csrf.exigir)]
    Actor = Annotated[Usuario, Depends(autenticacion.usuario)]

    def errores(error: str | None) -> dict:
        return {"mensajes": [{"tipo": "danger", "texto": error}] if error else []}

    # --- Plan de pago de una convocatoria ------------------------------------------------------------

    def pagina_plan(request: Request, actor: Actor, convocatoria_id: int, texto: dict | None = None,
                    error: str | None = None) -> HTMLResponse:
        convocatoria, plan = planes.plan(actor, convocatoria_id)
        return vistas.pagina(request, "pagos/plan.html", {
            "c": convocatoria, "plan": plan, "estados": NOMBRES_ESTADO, "monedas": list(MONEDAS.items()),
            "texto": texto or texto_plan(plan), "mostrar_importe": mostrar_importe, **errores(error),
        }, estado=422 if error else 200)

    @router.get("/convocatorias/{convocatoria_id}/plan")
    def ver_plan(request: Request, actor: Actor, convocatoria_id: Id) -> HTMLResponse:
        return pagina_plan(request, actor, convocatoria_id)

    @router.post("/convocatorias/{convocatoria_id}/plan", dependencies=csrf)
    def guardar_plan(request: Request, actor: Actor, convocatoria_id: Id,
                     formulario: Annotated[FormularioPlan, Depends()]) -> Response:
        try:
            planes.guardar(actor, convocatoria_id, formulario.plan())
        except ReglaIncumplida as error:
            return pagina_plan(request, actor, convocatoria_id, formulario.texto, error.mensaje)
        return vistas.redirigir(f"/panel/convocatorias/{convocatoria_id}/plan",
                                ["Plan de pago guardado. El chat ya lo publica así."])

    @router.post("/convocatorias/{convocatoria_id}/plan/eliminar", dependencies=csrf)
    def eliminar_plan(actor: Actor, convocatoria_id: Id) -> Response:
        url = f"/panel/convocatorias/{convocatoria_id}/plan"
        try:
            planes.eliminar(actor, convocatoria_id)
        except ReglaIncumplida as error:
            return vistas.redirigir(url, [error.mensaje], tipo="danger")
        return vistas.redirigir(url, ["Se eliminó el plan de pago."])

    # --- Medios de pago (cuentas bancarias institucionales) ----------------------------------------------

    @router.get("/medios-pago")
    def lista_medios(request: Request, actor: Actor) -> HTMLResponse:
        return vistas.pagina(request, "pagos/medios.html", {"medios": medios.listar(actor)})

    def pagina_cuenta(request: Request, actor: Actor, medio_id: int | None, texto: dict | None = None,
                      error: str | None = None) -> HTMLResponse:
        medio = medios.cuenta(actor, medio_id) if medio_id else None
        if medio is None:
            actor.exigir_permiso("gestionar_configuracion")
        cuenta = medio.cuenta if medio else None
        return vistas.pagina(request, "pagos/cuenta.html", {
            "medio": medio, "tipos_cuenta": [(t, t) for t in TIPOS_CUENTA],
            "texto": texto or {k: (getattr(cuenta, k) or "") if cuenta else "" for k in
                               ("banco", "tipo_cuenta", "numero_cuenta", "titular", "nit")},
            **errores(error),
        }, estado=422 if error else 200)

    @router.get("/medios-pago/nuevo")
    def nueva_cuenta(request: Request, actor: Actor) -> HTMLResponse:
        return pagina_cuenta(request, actor, None)

    @router.post("/medios-pago", dependencies=csrf)
    def registrar_cuenta(request: Request, actor: Actor,
                         formulario: Annotated[FormularioCuenta, Depends()]) -> Response:
        try:
            medios.registrar(actor, formulario.cuenta())
        except ReglaIncumplida as error:
            return pagina_cuenta(request, actor, None, formulario.texto, error.mensaje)
        return vistas.redirigir("/panel/medios-pago", ["Cuenta registrada. El chat ya la ofrece para pagar."])

    @router.get("/medios-pago/{medio_id}")
    def ver_cuenta(request: Request, actor: Actor, medio_id: Id) -> HTMLResponse:
        return pagina_cuenta(request, actor, medio_id)

    @router.post("/medios-pago/{medio_id}", dependencies=csrf)
    def editar_cuenta(request: Request, actor: Actor, medio_id: Id,
                      formulario: Annotated[FormularioCuenta, Depends()]) -> Response:
        try:
            medios.editar(actor, medio_id, formulario.cuenta())
        except ReglaIncumplida as error:
            return pagina_cuenta(request, actor, medio_id, formulario.texto, error.mensaje)
        return vistas.redirigir("/panel/medios-pago", ["Cambios guardados."])

    @router.post("/medios-pago/{medio_id}/habilitar", dependencies=csrf)
    def habilitar(actor: Actor, medio_id: Id, habilitado: Campo = "") -> Response:
        activo = habilitado == "si"
        medios.habilitar(actor, medio_id, activo)
        return vistas.redirigir("/panel/medios-pago", [
            "La cuenta está habilitada: el chat la ofrece." if activo
            else "La cuenta está deshabilitada: el chat ya no la ofrece, pero sus datos se conservan."])

    @router.post("/medios-pago/{medio_id}/eliminar", dependencies=csrf)
    def eliminar_cuenta(actor: Actor, medio_id: Id) -> Response:
        try:
            medios.eliminar(actor, medio_id)
        except ReglaIncumplida as error:
            return vistas.redirigir("/panel/medios-pago", [error.mensaje], tipo="danger")
        return vistas.redirigir("/panel/medios-pago", ["Se eliminó la cuenta."])

    # --- Descuentos -----------------------------------------------------------------------------------

    @router.get("/descuentos")
    def lista_descuentos(request: Request, actor: Actor) -> HTMLResponse:
        lista, _ = descuentos.listar(actor)
        # Mismo formato que el chat: «20 %», «12,5 %».
        return vistas.pagina(request, "pagos/descuentos.html",
                             {"descuentos": lista, "mostrar_porcentaje": formatear_porcentaje})

    def pagina_descuento(request: Request, actor: Actor, descuento_id: int | None, texto: dict | None = None,
                         error: str | None = None) -> HTMLResponse:
        if descuento_id:
            guardado, perfiles = descuentos.descuento(actor, descuento_id)
        else:
            guardado, (_, perfiles) = None, descuentos.listar(actor)
        actual = guardado.datos.perfil_id if guardado else None
        # Los perfiles desactivados no se ofrecen, salvo el que ya tiene este descuento.
        opciones = [(p.id, p.nombre if p.activo else f"{p.nombre} (desactivado)")
                    for p in perfiles if p.activo or p.id == actual]
        return vistas.pagina(request, "pagos/descuento.html", {
            "descuento": guardado, "opciones_perfil": opciones,
            "texto": texto or texto_descuento(guardado.datos if guardado else None), **errores(error),
        }, estado=422 if error else 200)

    @router.get("/descuentos/nuevo")
    def nuevo_descuento(request: Request, actor: Actor) -> HTMLResponse:
        return pagina_descuento(request, actor, None)

    @router.post("/descuentos", dependencies=csrf)
    def registrar_descuento(request: Request, actor: Actor,
                            formulario: Annotated[FormularioDescuento, Depends()]) -> Response:
        try:
            descuentos.registrar(actor, formulario.descuento())
        except ReglaIncumplida as error:
            return pagina_descuento(request, actor, None, formulario.texto, error.mensaje)
        return vistas.redirigir("/panel/descuentos", ["Descuento registrado. El chat ya lo informa."])

    @router.get("/descuentos/{descuento_id}")
    def ver_descuento(request: Request, actor: Actor, descuento_id: Id) -> HTMLResponse:
        return pagina_descuento(request, actor, descuento_id)

    @router.post("/descuentos/{descuento_id}", dependencies=csrf)
    def editar_descuento(request: Request, actor: Actor, descuento_id: Id,
                         formulario: Annotated[FormularioDescuento, Depends()]) -> Response:
        try:
            descuentos.editar(actor, descuento_id, formulario.descuento())
        except ReglaIncumplida as error:
            return pagina_descuento(request, actor, descuento_id, formulario.texto, error.mensaje)
        return vistas.redirigir("/panel/descuentos", ["Cambios guardados."])

    @router.post("/descuentos/{descuento_id}/eliminar", dependencies=csrf)
    def eliminar_descuento(actor: Actor, descuento_id: Id) -> Response:
        nombre = descuentos.eliminar(actor, descuento_id)
        return vistas.redirigir("/panel/descuentos", [f"Se eliminó «{nombre}»."])

    return router
