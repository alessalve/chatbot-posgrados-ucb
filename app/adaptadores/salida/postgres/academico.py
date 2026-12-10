"""Contenido académico (módulos, diplomados) para el RAG: implementa CatalogoAcademico."""

from psycopg.rows import class_row

from app.adaptadores.salida.postgres.conexion import Conectar
from app.dominio.academico import DatosModulo
from app.dominio.oferta import EstadoOferta


class AcademicoPostgres:
    def __init__(self, conectar: Conectar):
        self.conectar = conectar

    def estado_convocatoria(self, convocatoria_id: int) -> EstadoOferta | None:
        with self.conectar() as conexion:
            fila = conexion.execute(
                "SELECT estado_oferta FROM convocatorias WHERE id = %s",
                (convocatoria_id,),
            ).fetchone()
            return fila[0] if fila else None

    def buscar_modulo(self, convocatoria_id: int, orden: int) -> DatosModulo | None:
        with self.conectar() as conexion:
            with conexion.cursor(row_factory=class_row(DatosModulo)) as cursor:
                cursor.execute(
                    """
                    SELECT orden, nombre, tipo, descripcion
                    FROM contenidos_academicos
                    WHERE convocatoria_id = %s AND orden = %s
                    """,
                    (convocatoria_id, orden),
                )
                return cursor.fetchone()

    def listar_modulos(self, convocatoria_id: int) -> list[DatosModulo]:
        with self.conectar() as conexion:
            with conexion.cursor(row_factory=class_row(DatosModulo)) as cursor:
                cursor.execute(
                    """
                    SELECT orden, nombre, tipo, descripcion
                    FROM contenidos_academicos
                    WHERE convocatoria_id = %s
                      AND descripcion IS NOT NULL  -- es opcional (migración 16)
                    ORDER BY orden
                    """,
                    (convocatoria_id,),
                )
                return cursor.fetchall()
