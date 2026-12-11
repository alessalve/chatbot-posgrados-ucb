"""Generación de páginas del panel con Jinja2.

Jinja2 escapa el HTML de toda variable: un nombre como «<script>…» se muestra como
texto y no se ejecuta. Nunca se usa el filtro `|safe` con datos de la base o de un
formulario.
"""

from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.adaptadores.entrada.panel.sesion import ProteccionCsrf

CARPETA_PLANTILLAS = Path(__file__).resolve().parent / "plantillas"


class Vistas:
    def __init__(self, csrf: ProteccionCsrf):
        self.csrf = csrf
        self.plantillas = Jinja2Templates(directory=CARPETA_PLANTILLAS)

    def pagina(
        self,
        request: Request,
        plantilla: str,
        contexto: dict[str, Any] | None = None,
        estado: int = 200,
        cabeceras: dict[str, str] | None = None,
    ) -> HTMLResponse:
        """Devuelve la página con el token CSRF disponible en la plantilla (`csrf`)
        y lo deja en la cookie si es nuevo."""
        token = self.csrf.token(request)
        respuesta = self.plantillas.TemplateResponse(
            request,
            plantilla,
            {"csrf": token, "menu": [], "mensajes": [], **(contexto or {})},
            status_code=estado,
            headers=cabeceras,
        )
        self.csrf.recordar(request, respuesta, token)
        return respuesta
