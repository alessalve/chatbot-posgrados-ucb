"""Archivos que el chat puede enlazar: implementa CatalogoArchivos."""

from app.adaptadores.salida.postgres.conexion import Conectar

# Solo estos tipos se entregan por la ruta pública; los QR de pago y las plantillas no.
TIPOS_PUBLICOS = ("guia_titulacion", "brochure", "afiche", "documento_informativo")  # migración 24


class ArchivosPostgres:
    def __init__(self, conectar: Conectar):
        self.conectar = conectar

    def buscar_archivo(self, archivo_id: int) -> tuple[str, str, str] | None:
        with self.conectar() as conexion:
            return conexion.execute(
                """
                SELECT nombre_archivo, tipo_mime, ruta_almacenamiento
                FROM archivos
                WHERE id = %s AND vigente AND tipo = ANY(%s)
                """,
                (archivo_id, list(TIPOS_PUBLICOS)),
            ).fetchone()
