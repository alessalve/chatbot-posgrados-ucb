from collections.abc import Callable

from psycopg import Connection
from psycopg.rows import class_row

from app.consultas import DatosConsulta, DatosModulo, EstadoOferta


class CatalogoPostgres:
    def __init__(self, conectar: Callable[[], Connection]):
        self.conectar = conectar

    def buscar(
        self, convocatoria_id: int, plan_pago: str | None
    ) -> DatosConsulta | None:
        with self.conectar() as conexion:
            with conexion.cursor(row_factory=class_row(DatosConsulta)) as cursor:
                cursor.execute(
                    """
                    SELECT c.estado_oferta,
                           c.fecha_inicio_programada AS fecha_inicio,
                           ARRAY(
                               SELECT todos.nombre
                               FROM planes_pago todos
                               WHERE todos.convocatoria_id = c.id
                               ORDER BY todos.id
                           ) AS planes_disponibles,
                           p.nombre AS plan,
                           p.pago_inicial,
                           p.moneda,
                           p.requiere_pago_inicial_para_inscripcion AS pago_requerido
                    FROM convocatorias c
                    LEFT JOIN planes_pago p
                        ON p.convocatoria_id = c.id
                       AND lower(p.nombre) = lower(btrim(%s))
                    WHERE c.id = %s
                    """,
                    (plan_pago, convocatoria_id),
                )
                return cursor.fetchone()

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
                    FROM modulos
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
                    FROM modulos
                    WHERE convocatoria_id = %s
                      AND btrim(descripcion) <> ''
                    ORDER BY orden
                    """,
                    (convocatoria_id,),
                )
                return cursor.fetchall()