"""Cabeceras de seguridad de todas las respuestas del panel.

Es un middleware ASGI: se aplica también a los errores 404 y a los archivos
estáticos, no solo a las rutas que lo recuerden. Las rutas del chat no cambian.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

PREFIJO = "/panel"

# Content-Security-Policy: el navegador solo ejecuta scripts y aplica estilos que
# vengan del propio servidor. Bloquea scripts en línea, de otros dominios y eval():
# si alguien lograra inyectar HTML, ese código no se ejecutaría.
# img-src admite data: porque Bootstrap dibuja casillas y flechas con SVG en línea.
POLITICA_CONTENIDO = "; ".join((
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    "form-action 'self'",
    "frame-ancestors 'none'",
    "base-uri 'none'",
    "object-src 'none'",
))

CABECERAS = {
    "Content-Security-Policy": POLITICA_CONTENIDO,
    "X-Frame-Options": "DENY",  # nadie puede mostrar el panel dentro de un iframe (clickjacking)
    # Ninguna dirección del panel sale hacia otro sitio: los enlaces de activación
    # llevan un token en la URL.
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",  # el navegador no adivina el tipo de un archivo
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def es_ruta_del_panel(ruta: str) -> bool:
    return ruta == PREFIJO or ruta.startswith(PREFIJO + "/")


class CabecerasDelPanel:
    def __init__(self, aplicacion: ASGIApp):
        self.aplicacion = aplicacion

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not es_ruta_del_panel(scope["path"]):
            await self.aplicacion(scope, receive, send)
            return

        async def enviar(mensaje: Message) -> None:
            if mensaje["type"] == "http.response.start":
                cabeceras = MutableHeaders(scope=mensaje)
                cabeceras.update(CABECERAS)
                # Las páginas pueden mostrar datos personales: que el navegador no las
                # guarde en caché. Los estáticos (CSS, JS) sí se guardan.
                if cabeceras.get("content-type", "").startswith("text/html"):
                    cabeceras["Cache-Control"] = "no-store"
            await send(mensaje)

        await self.aplicacion(scope, receive, enviar)
