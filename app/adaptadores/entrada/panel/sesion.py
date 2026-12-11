"""Cookies del panel y protección contra CSRF.

CSRF (falsificación de solicitudes entre sitios): una página maliciosa podría
enviar un formulario al panel aprovechando la cookie de sesión de una persona
que ya ingresó. Para impedirlo, cada formulario lleva un token que esa página no
puede leer, y el servidor lo compara con el de la cookie (patrón «doble envío»).

Tres capas se suman:
- la cookie lleva SameSite=Strict: el navegador no la envía desde otro sitio;
- en producción (HTTPS) el nombre lleva el prefijo __Host-, que obliga a Secure,
  a la ruta / y a que ningún subdominio pueda fijarla;
- el token del formulario debe coincidir con el de la cookie.

La sesión con usuario (cookie `sesion`, hash del token en la tabla `sesiones`)
llega en la etapa 1; aquí solo se define cómo se nombra y se lee.
"""

import hmac
import secrets
from dataclasses import dataclass

from fastapi import HTTPException, Request
from fastapi.responses import Response

CAMPO_CSRF = "csrf"
CABECERA_CSRF = "X-CSRF-Token"
LONGITUD_MINIMA_TOKEN = 32


@dataclass(frozen=True)
class CookiesDelPanel:
    """En desarrollo (http://localhost) las cookies no pueden ser Secure: el navegador
    no las devolvería. En producción, con HTTPS, sí."""

    seguras: bool

    def _nombre(self, base: str) -> str:
        return f"__Host-panel_{base}" if self.seguras else f"panel_{base}"

    @property
    def csrf(self) -> str:
        return self._nombre("csrf")

    @property
    def sesion(self) -> str:
        return self._nombre("sesion")

    def fijar(self, respuesta: Response, nombre: str, valor: str) -> None:
        # HttpOnly: el JavaScript de la página no puede leerla, así un script inyectado
        # no se la lleva.
        respuesta.set_cookie(
            nombre, valor, httponly=True, secure=self.seguras, samesite="strict", path="/"
        )

    def leer_sesion(self, request: Request) -> str | None:
        """Token de sesión en claro, tal como lo envió el navegador (etapa 1)."""
        return request.cookies.get(self.sesion) or None


class ProteccionCsrf:
    def __init__(self, cookies: CookiesDelPanel):
        self.cookies = cookies

    def token(self, request: Request) -> str:
        """El token de la cookie, o uno nuevo si no hay o no tiene la forma esperada."""
        actual = request.cookies.get(self.cookies.csrf, "")
        return actual if len(actual) >= LONGITUD_MINIMA_TOKEN else secrets.token_urlsafe(32)

    def recordar(self, request: Request, respuesta: Response, token: str) -> None:
        """Guarda el token en la cookie si todavía no estaba."""
        if request.cookies.get(self.cookies.csrf) != token:
            self.cookies.fijar(respuesta, self.cookies.csrf, token)

    async def exigir(self, request: Request) -> None:
        """Dependencia de toda ruta que modifica algo (POST, PUT, DELETE).

        Acepta el token en el campo `csrf` de un formulario o en la cabecera
        X-CSRF-Token, que HTMX agrega a cada solicitud."""
        esperado = request.cookies.get(self.cookies.csrf, "")
        recibido = request.headers.get(CABECERA_CSRF)
        if recibido is None:
            formulario = await request.form()
            valor = formulario.get(CAMPO_CSRF)
            recibido = valor if isinstance(valor, str) else ""
        # compare_digest tarda lo mismo acierte o no: no se puede adivinar el token
        # midiendo tiempos de respuesta.
        if len(esperado) < LONGITUD_MINIMA_TOKEN or not hmac.compare_digest(esperado, recibido):
            raise HTTPException(403, "La página venció o la solicitud no vino del panel. "
                                     "Recarga la página e inténtalo de nuevo.")
