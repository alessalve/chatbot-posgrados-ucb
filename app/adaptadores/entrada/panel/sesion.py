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

La sesión con usuario va en otra cookie (`sesion`): el navegador guarda el token y
la base, solo su huella SHA-256. Al ingresar se emiten un token de sesión y un token
CSRF nuevos, así un token fijado antes del ingreso no sirve después.
"""

import hmac
import secrets
from dataclasses import dataclass

from fastapi import HTTPException, Request
from fastapi.responses import Response

from app.aplicacion.panel.acceso import ServiciosAcceso
from app.dominio.seguridad import Usuario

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

    @property
    def avisos(self) -> str:
        return self._nombre("avisos")

    def fijar(self, respuesta: Response, nombre: str, valor: str) -> None:
        # HttpOnly: el JavaScript de la página no puede leerla, así un script inyectado
        # no se la lleva.
        respuesta.set_cookie(
            nombre, valor, httponly=True, secure=self.seguras, samesite="strict", path="/"
        )

    def leer_sesion(self, request: Request) -> str | None:
        """Token de sesión en claro, tal como lo envió el navegador."""
        return request.cookies.get(self.sesion) or None

    def borrar(self, respuesta: Response, nombre: str) -> None:
        respuesta.delete_cookie(nombre, path="/", secure=self.seguras, httponly=True, samesite="strict")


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

    def renovar(self, respuesta: Response) -> None:
        """Token nuevo al ingresar y al salir (evita que se reutilice uno anterior)."""
        self.cookies.fijar(respuesta, self.cookies.csrf, secrets.token_urlsafe(32))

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


class SesionRequerida(Exception):
    """No hay sesión vigente: el panel lleva al formulario de ingreso."""


class Autenticacion:
    """Dependencia de toda ruta que necesita a alguien que ingresó al panel."""

    def __init__(self, acceso: ServiciosAcceso, cookies: CookiesDelPanel):
        self.acceso = acceso
        self.cookies = cookies

    def usuario(self, request: Request) -> Usuario:
        usuario = self.acceso.usuario_de_la_sesion(self.cookies.leer_sesion(request))
        if usuario is None:
            raise SesionRequerida()
        request.state.usuario = usuario  # para el menú y el encabezado de las páginas
        return usuario
