"""Entrega de archivos enlazados por el chat (por ejemplo, la guía de titulación).

No pide la clave de prueba: el enlace se abre desde el navegador o desde WhatsApp,
que no envían cabeceras. Solo entrega archivos vigentes de tipos públicos y nunca
fuera de la carpeta de almacenamiento.
"""

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.aplicacion.puertos import CatalogoArchivos


def crear_router_archivos(catalogo: CatalogoArchivos, almacenamiento: Path) -> APIRouter:
    router = APIRouter(include_in_schema=False)
    raiz = almacenamiento.resolve()

    @router.get("/archivos/{archivo_id}")
    def entregar_archivo(archivo_id: int) -> FileResponse:
        encontrado = catalogo.buscar_archivo(archivo_id)
        if encontrado is None:
            raise HTTPException(404, "Archivo no encontrado.")
        nombre, tipo_mime, ruta = encontrado
        archivo = (raiz / ruta).resolve()
        if not archivo.is_relative_to(raiz) or not archivo.is_file():
            raise HTTPException(404, "Archivo no encontrado.")
        return FileResponse(archivo, media_type=tipo_mime, filename=nombre,
                            content_disposition_type="inline")

    return router
