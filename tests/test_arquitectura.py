"""Regla de dependencias: cada capa importa solo hacia el centro.

    dominio  ←  aplicacion  ←  adaptadores  ←  composicion / main

Si alguien importa psycopg en un caso de uso, o un adaptador en el dominio, esta
prueba falla y señala el archivo. Lee los import con el módulo ast, sin ejecutarlos.
"""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "app"

TECNOLOGIAS = ("fastapi", "starlette", "pydantic", "psycopg", "dotenv", "urllib", "uvicorn",
               "jinja2", "multipart", "argon2", "openpyxl", "httpx", "smtplib")

# Capa → prefijos de import prohibidos.
PROHIBIDOS = {
    "dominio": ("app.aplicacion", "app.adaptadores", "app.composicion", "app.main",
                "app.configuracion", *TECNOLOGIAS),
    "aplicacion": ("app.adaptadores", "app.composicion", "app.main", "app.configuracion",
                   *TECNOLOGIAS),
    "adaptadores/salida": ("app.adaptadores.entrada", "app.composicion", "app.main",
                           "fastapi"),
    "adaptadores/entrada": ("app.adaptadores.salida", "app.composicion", "app.main",
                            "psycopg"),
    # Los dos adaptadores de entrada son independientes: el panel no usa el del chat
    # ni el chat el del panel. Cada uno se puede cambiar sin tocar el otro.
    "adaptadores/entrada/panel": ("app.adaptadores.entrada.http",),
    "adaptadores/entrada/http": ("app.adaptadores.entrada.panel",),
}

# Carpetas que deben existir y tener código (evita que una prueba pase en vacío).
CAPAS = (*PROHIBIDOS, "aplicacion/panel")


def importaciones(archivo: Path) -> set[str]:
    arbol = ast.parse(archivo.read_text(encoding="utf-8"))
    nombres: set[str] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            nombres.update(alias.name for alias in nodo.names)
        elif isinstance(nodo, ast.ImportFrom) and nodo.module:
            nombres.add(nodo.module)
    return nombres


def casos():
    for capa, prohibidos in PROHIBIDOS.items():
        for archivo in sorted((APP / capa).rglob("*.py")):
            yield pytest.param(archivo, prohibidos, id=f"{capa}:{archivo.relative_to(APP / capa)}")


@pytest.mark.parametrize(("archivo", "prohibidos"), list(casos()))
def test_cada_capa_importa_solo_hacia_el_centro(archivo, prohibidos):
    infracciones = sorted(
        nombre
        for nombre in importaciones(archivo)
        if any(nombre == p or nombre.startswith(p + ".") for p in prohibidos)
    )
    assert not infracciones, f"{archivo.name} no debería importar {infracciones}"


def test_todas_las_capas_tienen_archivos():
    # Evita que la prueba anterior pase en vacío si se renombra una carpeta.
    for capa in CAPAS:
        assert list((APP / capa).rglob("*.py")), capa
