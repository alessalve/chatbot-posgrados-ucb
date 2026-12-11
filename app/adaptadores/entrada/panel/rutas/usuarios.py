"""Gestión de cuentas del panel (administrador).

El permiso `gestionar_usuarios` lo comprueba cada caso de uso; esta capa no decide
quién puede qué. Si falta, el caso de uso lanza PermisoDenegado y errores.py
responde 403.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Path, Request
from fastapi.responses import HTMLResponse, Response

from app.adaptadores.entrada.panel.sesion import Autenticacion
from app.adaptadores.entrada.panel.vistas import Vistas
from app.aplicacion.panel.usuarios import ServiciosUsuarios
from app.dominio.errores import ReglaIncumplida
from app.dominio.seguridad import ROLES, DatosCuenta, Usuario

Campo = Annotated[str, Form()]
# Un número fuera del rango de bigint haría fallar la consulta: se responde 404 antes.
Id = Annotated[int, Path(gt=0, lt=2**63)]


def entero(valor: str) -> int | None:
    return int(valor) if valor.strip().isdigit() else None


def leer_datos(nombre: str, correo: str, rol: str, departamento: str, carrera: str) -> DatosCuenta:
    # Un rol desconocido llega tal cual: DatosCuenta.validada lo rechaza con su mensaje.
    return DatosCuenta(nombre, correo, rol, entero(departamento), entero(carrera))  # type: ignore[arg-type]


def crear_router_usuarios(vistas: Vistas, usuarios: ServiciosUsuarios, autenticacion: Autenticacion) -> APIRouter:
    router = APIRouter(prefix="/panel/usuarios", include_in_schema=False)
    csrf = [Depends(vistas.csrf.exigir)]
    Actor = Annotated[Usuario, Depends(autenticacion.usuario)]

    def formulario(request: Request, actor: Usuario, datos: DatosCuenta, cuenta=None,
                   error: str | None = None) -> HTMLResponse:
        return vistas.pagina(
            request, "usuarios/formulario.html",
            {"datos": datos, "cuenta": cuenta, "roles": ROLES, "opciones": usuarios.opciones(actor),
             "mensajes": [{"tipo": "danger", "texto": error}] if error else []},
            estado=422 if error else 200,
        )

    @router.get("")
    def lista(request: Request, actor: Actor) -> HTMLResponse:
        return vistas.pagina(request, "usuarios/lista.html", {"cuentas": usuarios.listar(actor), "roles": ROLES})

    @router.get("/nuevo")
    def nuevo(request: Request, actor: Actor) -> HTMLResponse:
        return formulario(request, actor, DatosCuenta("", "", "responsable_academico"))

    @router.get("/cargo")
    def cargo(request: Request, actor: Actor, rol: str = "", departamento: str = "",
              carrera: str = "") -> HTMLResponse:
        """Fragmento para HTMX: al cambiar el rol, muestra la lista de departamentos o de
        carreras sin recargar la página."""
        datos = leer_datos("", "", rol, departamento, carrera)
        return vistas.pagina(request, "usuarios/cargo.html",
                             {"datos": datos, "opciones": usuarios.opciones(actor)})

    @router.post("", dependencies=csrf)
    def invitar(request: Request, actor: Actor, nombre: Campo = "", correo: Campo = "",
                rol: Campo = "", departamento: Campo = "", carrera: Campo = "") -> Response:
        datos = leer_datos(nombre, correo, rol, departamento, carrera)
        try:
            resultado = usuarios.invitar(actor, datos)
        except ReglaIncumplida as error:
            return formulario(request, actor, datos, error=error.mensaje)
        return vistas.redirigir("/panel/usuarios", [f"Se dio acceso a {datos.nombre.strip()}.", *resultado.avisos])

    @router.get("/{usuario_id}")
    def ver(request: Request, actor: Actor, usuario_id: Id) -> HTMLResponse:
        cuenta = usuarios.buscar(actor, usuario_id)
        datos = DatosCuenta(cuenta.nombre, cuenta.correo, cuenta.rol, cuenta.departamento_id, cuenta.carrera_id)
        return formulario(request, actor, datos, cuenta)

    @router.post("/{usuario_id}", dependencies=csrf)
    def editar(request: Request, actor: Actor, usuario_id: Id, nombre: Campo = "", correo: Campo = "",
               rol: Campo = "", departamento: Campo = "", carrera: Campo = "") -> Response:
        datos = leer_datos(nombre, correo, rol, departamento, carrera)
        try:
            resultado = usuarios.editar(actor, usuario_id, datos)
        except ReglaIncumplida as error:
            return formulario(request, actor, datos, usuarios.buscar(actor, usuario_id), error.mensaje)
        return vistas.redirigir(f"/panel/usuarios/{usuario_id}", ["Cambios guardados.", *resultado.avisos])

    def accion(request: Request, usuario_id: int, operacion, aviso: str | None) -> Response:
        """Reenviar, desactivar y reactivar: si una regla lo impide, se vuelve a la ficha con el aviso."""
        try:
            resultado = operacion()
        except ReglaIncumplida as error:
            return vistas.redirigir(f"/panel/usuarios/{usuario_id}", [error.mensaje], tipo="danger")
        avisos = resultado.avisos if resultado else [aviso]
        return vistas.redirigir(f"/panel/usuarios/{usuario_id}", avisos)

    @router.post("/{usuario_id}/invitacion", dependencies=csrf)
    def reenviar(request: Request, actor: Actor, usuario_id: Id) -> Response:
        return accion(request, usuario_id, lambda: usuarios.reenviar_invitacion(actor, usuario_id), None)

    @router.post("/{usuario_id}/desactivar", dependencies=csrf)
    def desactivar(request: Request, actor: Actor, usuario_id: Id) -> Response:
        return accion(request, usuario_id, lambda: usuarios.desactivar(actor, usuario_id),
                      "La cuenta quedó desactivada y se cerraron sus sesiones.")

    @router.post("/{usuario_id}/reactivar", dependencies=csrf)
    def reactivar(request: Request, actor: Actor, usuario_id: Id) -> Response:
        return accion(request, usuario_id, lambda: usuarios.reactivar(actor, usuario_id),
                      "La cuenta quedó activa.")

    return router
