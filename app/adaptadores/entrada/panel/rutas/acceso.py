"""Entrada al panel: ingresar, salir, activar la cuenta y restablecer la contraseña.

Las rutas solo traducen HTTP: leen el formulario, llaman al caso de uso y eligen qué
página mostrar. Las reglas (contraseña, vigencia del enlace, límite de intentos)
están en el dominio y en la aplicación.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, Response

from app.adaptadores.entrada.panel.sesion import Autenticacion
from app.adaptadores.entrada.panel.vistas import Vistas
from app.aplicacion.panel.acceso import ServiciosAcceso
from app.dominio.errores import CredencialesInvalidas, DemasiadosIntentos, ReglaIncumplida
from app.dominio.seguridad import Usuario

Campo = Annotated[str, Form()]

AVISO_RESTABLECIMIENTO = (
    "Si el correo tiene una cuenta activa, en unos minutos recibirás un enlace para elegir "
    "una contraseña nueva. Revisa también la carpeta de correo no deseado."
)


def crear_router_acceso(vistas: Vistas, acceso: ServiciosAcceso, autenticacion: Autenticacion) -> APIRouter:
    router = APIRouter(prefix="/panel", include_in_schema=False)
    csrf = [Depends(vistas.csrf.exigir)]
    cookies = vistas.cookies

    @router.get("")
    def inicio(request: Request) -> Response:
        if acceso.usuario_de_la_sesion(cookies.leer_sesion(request)):
            return vistas.redirigir("/panel/inicio")
        return vistas.redirigir("/panel/ingresar")

    @router.get("/ingresar")
    def formulario_ingreso(request: Request) -> HTMLResponse:
        return vistas.pagina(request, "acceso/ingresar.html")

    @router.post("/ingresar", dependencies=csrf)
    def ingresar(request: Request, correo: Campo = "", contrasena: Campo = "") -> Response:
        ip = request.client.host if request.client else "desconocida"
        try:
            sesion = acceso.ingresar(correo, contrasena, ip)
        except (CredencialesInvalidas, DemasiadosIntentos) as error:
            codigo = 429 if isinstance(error, DemasiadosIntentos) else 401
            return vistas.pagina(
                request, "acceso/ingresar.html",
                {"correo": correo, "mensajes": [{"tipo": "danger", "texto": error.mensaje}]},
                estado=codigo,
            )
        respuesta = vistas.redirigir("/panel/inicio")
        cookies.fijar(respuesta, cookies.sesion, sesion.token)
        vistas.csrf.renovar(respuesta)
        return respuesta

    @router.post("/salir", dependencies=csrf)
    def salir(request: Request) -> Response:
        acceso.salir(cookies.leer_sesion(request))
        respuesta = vistas.redirigir("/panel/ingresar", ["Cerraste tu sesión."], tipo="info")
        cookies.borrar(respuesta, cookies.sesion)
        vistas.csrf.renovar(respuesta)
        return respuesta

    # --- Enlace de activación o de restablecimiento --------------------------------------------

    @router.get("/acceso/{token}")
    def formulario_contrasena(request: Request, token: str) -> HTMLResponse:
        enlace = acceso.revisar_enlace(token)
        return vistas.pagina(request, "acceso/definir.html", {"enlace": enlace, "token": token},
                             estado=200 if enlace else 410)

    @router.post("/acceso/{token}", dependencies=csrf)
    def definir_contrasena(request: Request, token: str, contrasena: Campo = "",
                           repeticion: Campo = "") -> Response:
        try:
            acceso.definir_contrasena(token, contrasena, repeticion)
        except ReglaIncumplida as error:
            return vistas.pagina(
                request, "acceso/definir.html",
                {"enlace": acceso.revisar_enlace(token), "token": token,
                 "mensajes": [{"tipo": "danger", "texto": error.mensaje}]},
                estado=422,
            )
        respuesta = vistas.redirigir(
            "/panel/ingresar", ["Tu contraseña quedó guardada. Ya puedes ingresar con tu correo."]
        )
        cookies.borrar(respuesta, cookies.sesion)
        return respuesta

    @router.get("/restablecer")
    def formulario_restablecer(request: Request) -> HTMLResponse:
        return vistas.pagina(request, "acceso/restablecer.html")

    @router.post("/restablecer", dependencies=csrf)
    def restablecer(correo: Campo = "") -> Response:
        acceso.pedir_restablecimiento(correo)
        return vistas.redirigir("/panel/ingresar", [AVISO_RESTABLECIMIENTO], tipo="info")

    # --- Página principal ---------------------------------------------------------------------------

    @router.get("/inicio")
    def pagina_inicio(request: Request,
                      usuario: Annotated[Usuario, Depends(autenticacion.usuario)]) -> HTMLResponse:
        return vistas.pagina(request, "inicio.html")

    return router
