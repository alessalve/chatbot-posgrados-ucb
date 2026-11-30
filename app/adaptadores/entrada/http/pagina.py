"""Página de prueba del chat (sin dependencias externas)."""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, RedirectResponse

PAGINA_PRUEBA = Path(__file__).resolve().parent.parent / "web" / "prueba.html"

router = APIRouter(include_in_schema=False)


@router.get("/prueba")
def pagina_prueba() -> FileResponse:
    return FileResponse(PAGINA_PRUEBA)


@router.get("/")
def inicio() -> RedirectResponse:
    return RedirectResponse("/prueba")
