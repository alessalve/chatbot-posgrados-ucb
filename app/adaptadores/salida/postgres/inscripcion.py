"""Perfiles y pasos de inscripción: implementa CatalogoInscripcion."""

from psycopg.rows import class_row

from app.adaptadores.salida.postgres.conexion import Conectar
from app.aplicacion.modelos import DatosInscripcion, PlanResumen
from app.dominio.inscripcion import PasoProcedimiento, PerfilPostulante


class InscripcionPostgres:
    def __init__(self, conectar: Conectar):
        self.conectar = conectar

    def listar_perfiles(self) -> list[PerfilPostulante]:
        with self.conectar() as conexion:
            with conexion.cursor(row_factory=class_row(PerfilPostulante)) as cursor:
                return cursor.execute(
                    "SELECT codigo, nombre, descripcion FROM perfiles_postulante ORDER BY orden"
                ).fetchall()

    def buscar_inscripcion(self, convocatoria_id: int) -> DatosInscripcion | None:
        with self.conectar() as conexion:
            convocatoria = conexion.execute(
                """
                SELECT c.estado_oferta,
                       ca.nombre AS carrera,
                       ca.director_nombre,
                       ca.enlace_agenda_titulacion,
                       -- El enlace propio de la convocatoria tiene prioridad sobre
                       -- el institucional (convocatoria_id vacío).
                       (SELECT e.url
                        FROM enlaces e
                        WHERE e.tipo = 'formulario_inscripcion'
                          AND e.vigente
                          AND (e.convocatoria_id = c.id OR e.convocatoria_id IS NULL)
                        ORDER BY e.convocatoria_id IS NULL
                        LIMIT 1) AS formulario
                FROM convocatorias c
                JOIN programas p ON p.id = c.programa_id
                LEFT JOIN carreras ca ON ca.id = p.carrera_id
                WHERE c.id = %s
                """,
                (convocatoria_id,),
            ).fetchone()

            if convocatoria is None:
                return None

            with conexion.cursor(row_factory=class_row(PerfilPostulante)) as cursor:
                perfiles = cursor.execute(
                    "SELECT codigo, nombre FROM perfiles_postulante ORDER BY orden"
                ).fetchall()

            with conexion.cursor(row_factory=class_row(PasoProcedimiento)) as cursor:
                pasos = cursor.execute(
                    """
                    SELECT pp.orden,
                           pp.instruccion,
                           coalesce(
                               array_agg(pf.perfil ORDER BY pf.perfil)
                                   FILTER (WHERE pf.perfil IS NOT NULL),
                               '{}'
                           ) AS perfiles
                    FROM pasos_procedimiento pp
                    LEFT JOIN pasos_perfiles pf ON pf.paso_id = pp.id
                    WHERE pp.convocatoria_id = %s AND pp.vigente
                    GROUP BY pp.id
                    ORDER BY pp.orden
                    """,
                    (convocatoria_id,),
                ).fetchall()

            with conexion.cursor(row_factory=class_row(PlanResumen)) as cursor:
                planes = cursor.execute(
                    """
                    SELECT nombre, pago_inicial, moneda
                    FROM planes_pago
                    WHERE convocatoria_id = %s
                    ORDER BY id
                    """,
                    (convocatoria_id,),
                ).fetchall()

        estado, carrera, director, agenda, formulario = convocatoria
        return DatosInscripcion(
            estado_oferta=estado,
            perfiles=perfiles,
            pasos=pasos,
            planes=planes,
            formulario=formulario,
            carrera=carrera,
            director=director,
            agenda=agenda,
        )
