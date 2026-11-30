from collections.abc import Callable

from psycopg import Connection
from psycopg.rows import class_row

from app.consultas import (
    DatosConsulta,
    DatosInscripcion,
    DatosModulo,
    EstadoOferta,
    PasoProcedimiento,
    PerfilPostulante,
    PlanResumen,
)
from app.conversacion import ConvocatoriaVigente
from app.informacion import CuentaBancaria, FichaConvocatoria, ModuloResumen, PlanDetalle


class CatalogoPostgres:
    def __init__(self, conectar: Callable[[], Connection]):
        self.conectar = conectar

    def listar_vigentes(self) -> list[ConvocatoriaVigente]:
        with self.conectar() as conexion:
            with conexion.cursor(row_factory=class_row(ConvocatoriaVigente)) as cursor:
                return cursor.execute(
                    """
                    SELECT c.id, p.nombre AS programa, c.numero_version, c.estado_oferta
                    FROM convocatorias c
                    JOIN programas p ON p.id = c.programa_id
                    WHERE c.estado_oferta IN ('programada', 'inscripciones_abiertas')
                    ORDER BY p.nombre, c.numero_version DESC
                    """
                ).fetchall()

    def listar_perfiles(self) -> list[PerfilPostulante]:
        with self.conectar() as conexion:
            with conexion.cursor(row_factory=class_row(PerfilPostulante)) as cursor:
                return cursor.execute(
                    "SELECT codigo, nombre FROM perfiles_postulante ORDER BY orden"
                ).fetchall()

    def buscar_ficha(self, convocatoria_id: int) -> FichaConvocatoria | None:
        with self.conectar() as conexion:
            fila = conexion.execute(
                """
                SELECT c.id, p.nombre, c.numero_version, c.estado_oferta, c.resumen,
                       c.aprendizajes, c.modalidad, c.descripcion_modalidad,
                       c.fecha_inicio_programada, c.fecha_fin_programada, c.horario_general
                FROM convocatorias c
                JOIN programas p ON p.id = c.programa_id
                WHERE c.id = %s
                """,
                (convocatoria_id,),
            ).fetchone()
            if fila is None:
                return None

            with conexion.cursor(row_factory=class_row(ModuloResumen)) as cursor:
                modulos = cursor.execute(
                    """
                    SELECT m.orden, m.nombre, m.tipo,
                           coalesce(
                               array_agg(d.nombre_completo ORDER BY d.nombre_completo)
                                   FILTER (WHERE d.id IS NOT NULL),
                               '{}'
                           ) AS docentes
                    FROM modulos m
                    LEFT JOIN modulos_docentes md ON md.modulo_id = m.id
                    LEFT JOIN docentes d ON d.id = md.docente_id
                    WHERE m.convocatoria_id = %s
                    GROUP BY m.id
                    ORDER BY m.orden
                    """,
                    (convocatoria_id,),
                ).fetchall()

            with conexion.cursor(row_factory=class_row(PlanDetalle)) as cursor:
                planes = cursor.execute(
                    """
                    SELECT nombre, monto_total, pago_inicial, cantidad_cuotas, monto_cuota,
                           moneda,
                           requiere_pago_inicial_para_inscripcion AS pago_inicial_requerido
                    FROM planes_pago
                    WHERE convocatoria_id = %s
                    ORDER BY id
                    """,
                    (convocatoria_id,),
                ).fetchall()

            # Cuentas de la convocatoria primero y luego las institucionales.
            with conexion.cursor(row_factory=class_row(CuentaBancaria)) as cursor:
                cuentas = cursor.execute(
                    """
                    SELECT banco, tipo_cuenta, numero_cuenta, titular, nit,
                           permite_deposito, permite_transferencia
                    FROM medios_pago
                    WHERE tipo = 'cuenta_bancaria'
                      AND habilitado
                      AND (convocatoria_id = %s OR convocatoria_id IS NULL)
                      AND (vigente_desde IS NULL OR vigente_desde <= current_date)
                      AND (vigente_hasta IS NULL OR vigente_hasta >= current_date)
                    ORDER BY convocatoria_id IS NULL, id
                    """,
                    (convocatoria_id,),
                ).fetchall()

        (id_, programa, version, estado, resumen, aprendizajes, modalidad,
         descripcion_modalidad, inicio, fin, horario) = fila
        return FichaConvocatoria(
            convocatoria_id=id_,
            programa=programa,
            numero_version=version,
            estado_oferta=estado,
            resumen=resumen,
            aprendizajes=aprendizajes,
            modalidad=modalidad,
            descripcion_modalidad=descripcion_modalidad,
            fecha_inicio=inicio,
            fecha_fin=fin,
            horario_general=horario,
            modulos=modulos,
            planes=planes,
            cuentas=cuentas,
        )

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