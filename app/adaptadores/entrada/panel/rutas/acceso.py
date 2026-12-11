"""Entrada al panel.

Etapa 0: /panel lleva al formulario de ingreso y el envío del formulario ya exige
el token CSRF. La comprobación de la contraseña y la sesión llegan en la etapa 1.
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.adaptadores.entrada.panel.vistas import Vistas


def crear_router_acceso(vistas: Vistas) -> APIRouter:
    router = APIRouter(prefix="/panel", include_in_schema=False)

    @router.get("")
    def inicio() -> RedirectResponse:
        # 303: «mira esta otra dirección con GET». En la etapa 1, con sesión válida,
        # irá a la página principal del panel.
        return RedirectResponse("/panel/ingresar", status_code=303)

    @router.get("/ingresar")
    def formulario_ingreso(request: Request) -> HTMLResponse:
        return vistas.pagina(request, "acceso/ingresar.html")

    @router.post("/ingresar", dependencies=[Depends(vistas.csrf.exigir)])
    def ingresar(request: Request) -> HTMLResponse:
        aviso = {"tipo": "info", "texto": "El ingreso con contraseña se habilita en la etapa 1."}
        return vistas.pagina(request, "acceso/ingresar.html", {"mensajes": [aviso]})

    return router
