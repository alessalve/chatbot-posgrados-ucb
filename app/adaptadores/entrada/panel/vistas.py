"""Generación de páginas del panel con Jinja2.

Jinja2 escapa el HTML de toda variable: un nombre como «<script>…» se muestra como
texto y no se ejecuta. Nunca se usa el filtro `|safe` con datos de la base o de un
formulario.
"""

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from app.adaptadores.entrada.panel.sesion import ProteccionCsrf
from app.aplicacion.panel.puertos import Unidad
from app.dominio.seguridad import Permiso, Usuario

CARPETA_PLANTILLAS = Path(__file__).resolve().parent / "plantillas"


@dataclass(frozen=True)
class OpcionMenu:
    etiqueta: str
    url: str
    permiso: Permiso | None = None  # None: la ve cualquiera que haya ingresado


# Cada etapa agrega aquí su sección. Ocultar una opción es solo comodidad: el permiso
# se vuelve a comprobar en el caso de uso.
MENU = (
    OpcionMenu("Inicio", "/panel/inicio"),
    OpcionMenu("Convocatorias", "/panel/convocatorias", "editar_programa"),
    OpcionMenu("Interesados", "/panel/interesados", "ver_interesados"),
    OpcionMenu("Docentes", "/panel/docentes", "editar_programa"),
    OpcionMenu("Medios de pago", "/panel/medios-pago", "gestionar_configuracion"),
    OpcionMenu("Descuentos", "/panel/descuentos", "gestionar_configuracion"),
    OpcionMenu("Inscripción", "/panel/inscripcion", "gestionar_configuracion"),
    OpcionMenu("Titulación", "/panel/titulacion", "gestionar_configuracion"),
    OpcionMenu("Perfiles", "/panel/perfiles", "gestionar_configuracion"),
    OpcionMenu("Contactos", "/panel/contactos", "gestionar_configuracion"),
    OpcionMenu("Archivos", "/panel/archivos", "gestionar_configuracion"),
    OpcionMenu("Enlaces", "/panel/enlaces", "gestionar_configuracion"),
    OpcionMenu("Asignaciones", "/panel/asignaciones", "gestionar_asignaciones"),
    OpcionMenu("Usuarios", "/panel/usuarios", "gestionar_usuarios"),
)


def menu_para(usuario: Usuario | None, ruta: str) -> list[dict[str, Any]]:
    if usuario is None:
        return []
    return [
        {"etiqueta": opcion.etiqueta, "url": opcion.url, "activa": ruta.startswith(opcion.url)}
        for opcion in MENU
        if opcion.permiso is None or usuario.puede(opcion.permiso)
    ]


def fecha_hora(valor: datetime | None) -> str:
    return valor.astimezone().strftime("%d/%m/%Y %H:%M") if valor else "—"


def opciones_de(unidades: list[Unidad]) -> list[tuple[int, str]]:
    """Opciones de una lista desplegable de departamentos o carreras, con quién la tiene hoy."""
    return [(u.id, f"{u.nombre} · hoy: {u.responsable}" if u.responsable else u.nombre) for u in unidades]


class Vistas:
    def __init__(self, csrf: ProteccionCsrf):
        self.csrf = csrf
        self.cookies = csrf.cookies
        self.plantillas = Jinja2Templates(directory=CARPETA_PLANTILLAS)
        self.plantillas.env.filters["fecha_hora"] = fecha_hora
        self.plantillas.env.globals["opciones_de"] = opciones_de

    def pagina(
        self,
        request: Request,
        plantilla: str,
        contexto: dict[str, Any] | None = None,
        estado: int = 200,
        cabeceras: dict[str, str] | None = None,
    ) -> HTMLResponse:
        """Devuelve la página con el token CSRF disponible en la plantilla (`csrf`),
        el menú según los permisos y los avisos pendientes de la página anterior."""
        token = self.csrf.token(request)
        usuario = getattr(request.state, "usuario", None)
        contexto = {"mensajes": [], **(contexto or {})}
        pendientes = self._leer_avisos(request)
        respuesta = self.plantillas.TemplateResponse(
            request,
            plantilla,
            {
                **contexto,
                "csrf": token,
                "usuario": usuario,
                "menu": menu_para(usuario, request.url.path),
                "mensajes": pendientes + contexto["mensajes"],
            },
            status_code=estado,
            headers=cabeceras,
        )
        self.csrf.recordar(request, respuesta, token)
        if pendientes:
            self.cookies.borrar(respuesta, self.cookies.avisos)
        return respuesta

    def redirigir(self, url: str, avisos: list[str] | None = None, tipo: str = "success") -> RedirectResponse:
        """Después de guardar, se redirige (patrón POST/redirección/GET: recargar la página
        no repite la operación). Los avisos viajan en una cookie que dura un minuto y se
        borra al mostrarse; nunca en la URL, porque pueden llevar un correo."""
        respuesta = RedirectResponse(url, status_code=303)
        if avisos:
            mensajes = [{"tipo": tipo, "texto": texto} for texto in avisos]
            valor = base64.urlsafe_b64encode(json.dumps(mensajes).encode()).decode()
            respuesta.set_cookie(self.cookies.avisos, valor, max_age=60, httponly=True,
                                 secure=self.cookies.seguras, samesite="strict", path="/")
        return respuesta

    def _leer_avisos(self, request: Request) -> list[dict[str, str]]:
        valor = request.cookies.get(self.cookies.avisos)
        if not valor:
            return []
        try:
            mensajes = json.loads(base64.urlsafe_b64decode(valor))
        except (ValueError, binascii.Error):
            return []
        return [
            {"tipo": str(m.get("tipo", "info")), "texto": str(m.get("texto", ""))}
            for m in mensajes if isinstance(m, dict)
        ][:5]


def es_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


def redirigir_navegador(request: Request, url: str) -> Response:
    """Con HTMX, una redirección 303 se seguiría dentro del fragmento; HX-Redirect le pide
    a HTMX que cambie de página completa."""
    if es_htmx(request):
        return Response(status_code=200, headers={"HX-Redirect": url})
    return RedirectResponse(url, status_code=303)
