"""Traducción de errores a respuestas del panel, en un solo lugar.

Los casos de uso lanzan errores de dominio sin saber de HTTP; aquí se decide el
código y cómo se muestra:

| Error de dominio      | Código | Significado                                     |
|-----------------------|--------|-------------------------------------------------|
| ReglaIncumplida       | 422    | los datos no cumplen una regla del negocio      |
| PermisoDenegado       | 403    | el rol no tiene el permiso                      |
| NoEncontrado          | 404    | no existe o está fuera del alcance              |
| ConflictoDeRevision   | 409    | otra persona guardó antes                       |
| CredencialesInvalidas | 401    | correo o contraseña incorrectos                 |
| DemasiadosIntentos    | 429    | hay que esperar antes de volver a intentar      |

Sin sesión vigente (SesionRequerida), el panel lleva al formulario de ingreso.

Si la solicitud vino de HTMX, se devuelve solo el aviso y HTMX lo coloca en la zona
de mensajes de la página (#mensajes). Si no, se devuelve una página de error.
"""

from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import Response
from starlette.exceptions import HTTPException

from app.adaptadores.entrada.panel.seguridad import es_ruta_del_panel
from app.adaptadores.entrada.panel.sesion import SesionRequerida
from app.adaptadores.entrada.panel.vistas import Vistas, es_htmx, redirigir_navegador
from app.dominio.errores import (
    ConflictoDeRevision,
    CredencialesInvalidas,
    DemasiadosIntentos,
    ErrorDeDominio,
    NoEncontrado,
    PermisoDenegado,
    ReglaIncumplida,
)

CODIGOS: dict[type[ErrorDeDominio], int] = {
    ReglaIncumplida: 422,
    PermisoDenegado: 403,
    NoEncontrado: 404,
    ConflictoDeRevision: 409,
    CredencialesInvalidas: 401,
    DemasiadosIntentos: 429,
}

TITULOS = {
    401: "No se pudo ingresar",
    403: "No tienes permiso",
    404: "No se encontró",
    405: "Operación no disponible",
    409: "Cambios simultáneos",
    413: "Archivo demasiado grande",
    422: "Revisa los datos",
    429: "Espera un momento",
}

# Para los errores HTTP sin un texto propio, en lugar del texto en inglés de Starlette
# («Not Found»).
MENSAJES_HTTP = {
    404: "La página que buscas no existe.",
    405: "Esta operación no está disponible.",
}


def codigo_de(error: ErrorDeDominio) -> int:
    """Busca por herencia: una subclase futura de ReglaIncumplida también da 422."""
    for clase in type(error).__mro__:
        if clase in CODIGOS:
            return CODIGOS[clase]
    return 400


def registrar_errores(aplicacion: FastAPI, vistas: Vistas) -> None:
    def responder(request: Request, codigo: int, mensaje: str) -> Response:
        if es_htmx(request):
            return vistas.pagina(
                request, "fragmentos/alerta.html", {"texto": mensaje}, estado=codigo,
                cabeceras={"HX-Retarget": "#mensajes", "HX-Reswap": "innerHTML"},
            )
        titulo = TITULOS.get(codigo, "No se pudo completar la operación")
        return vistas.pagina(
            request, "error.html", {"titulo": titulo, "texto": mensaje}, estado=codigo
        )

    async def error_de_dominio(request: Request, error: Exception) -> Response:
        assert isinstance(error, ErrorDeDominio)
        return responder(request, codigo_de(error), error.mensaje)

    async def error_http(request: Request, error: Exception) -> Response:
        assert isinstance(error, HTTPException)
        # Fuera del panel (chat, archivos) se mantiene la respuesta JSON de siempre.
        if not es_ruta_del_panel(request.url.path):
            return await http_exception_handler(request, error)
        codigo = error.status_code
        mensaje = error.detail
        if mensaje == HTTPStatus(codigo).phrase:
            mensaje = MENSAJES_HTTP.get(codigo, "No se pudo completar la operación.")
        return responder(request, codigo, mensaje)

    async def datos_invalidos(request: Request, error: Exception) -> Response:
        # En el panel, un error de validación solo puede venir de la dirección (por
        # ejemplo /panel/usuarios/abc): los formularios leen sus campos como texto.
        if not es_ruta_del_panel(request.url.path):
            return await request_validation_exception_handler(request, error)
        return responder(request, 404, MENSAJES_HTTP[404])

    async def sin_sesion(request: Request, error: Exception) -> Response:
        respuesta = redirigir_navegador(request, "/panel/ingresar")
        vistas.cookies.borrar(respuesta, vistas.cookies.sesion)  # una cookie vencida no sirve
        return respuesta

    aplicacion.add_exception_handler(ErrorDeDominio, error_de_dominio)
    aplicacion.add_exception_handler(SesionRequerida, sin_sesion)
    aplicacion.add_exception_handler(RequestValidationError, datos_invalidos)
    aplicacion.add_exception_handler(HTTPException, error_http)

