"""Interesados, intereses y consultas derivadas: implementa RegistroInteresados."""

from typing import Literal

from psycopg.types.json import Jsonb

from app.adaptadores.salida.postgres.conexion import Conectar


class InteresadosPostgres:
    def __init__(self, conectar: Conectar):
        self.conectar = conectar

    def guardar_contacto(self, nombres: str, telefono: str, canal: str) -> int:
        """Registra a la persona o, si su número ya existe, actualiza su nombre."""
        with self.conectar() as conexion:
            (interesado_id,) = conexion.execute(
                """
                INSERT INTO interesados (nombres, telefono, canal_origen)
                VALUES (%s, %s, %s)
                ON CONFLICT (telefono) DO UPDATE
                SET nombres = EXCLUDED.nombres,
                    actualizado_en = now(),
                    version = interesados.version + 1
                RETURNING id
                """,
                (nombres, telefono, canal),
            ).fetchone()
            return interesado_id

    def registrar_interes(
        self,
        interesado_id: int,
        convocatoria_id: int,
        perfil: str | None,
        momento: Literal["actual", "futura"],
    ) -> None:
        """Interés en el programa de la convocatoria. Si ya hay uno abierto, no se duplica:
        se actualiza con lo último que pidió la persona (por ejemplo, de la versión actual
        a «avísenme de la próxima»). Si no cambia nada, no se toca la fila."""
        with self.conectar() as conexion:
            conexion.execute(
                """
                INSERT INTO intereses (interesado_id, programa_id, convocatoria_id, perfil, momento)
                SELECT %s, c.programa_id, CASE WHEN %s = 'actual' THEN c.id END, %s, %s
                FROM convocatorias c
                WHERE c.id = %s
                ON CONFLICT (interesado_id, programa_id) WHERE estado IN ('nuevo', 'contactado')
                DO UPDATE SET momento = EXCLUDED.momento,
                              convocatoria_id = EXCLUDED.convocatoria_id,
                              perfil = coalesce(EXCLUDED.perfil, intereses.perfil),
                              actualizado_en = now(),
                              version = intereses.version + 1
                WHERE (intereses.momento, intereses.convocatoria_id, intereses.perfil)
                      IS DISTINCT FROM
                      (EXCLUDED.momento, EXCLUDED.convocatoria_id, coalesce(EXCLUDED.perfil, intereses.perfil))
                """,
                (interesado_id, momento, perfil, momento, convocatoria_id),
            )

    def crear_consulta(
        self,
        conversacion_id: int,
        mensaje_id: int | None,
        interesado_id: int | None,
        convocatoria_id: int | None,
        pregunta: str,
        contexto: dict,
        motivo: str,
        area: str,
    ) -> int:
        with self.conectar() as conexion:
            (consulta_id,) = conexion.execute(
                """
                INSERT INTO consultas_pendientes (conversacion_id, mensaje_id, interesado_id,
                                                  convocatoria_id, pregunta, contexto, motivo, area)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (conversacion_id, mensaje_id, interesado_id, convocatoria_id, pregunta,
                 Jsonb(contexto), motivo, area),
            ).fetchone()
            return consulta_id

    def vincular_consultas(self, conversacion_id: int, interesado_id: int) -> int:
        """Asocia a la persona las consultas abiertas de la conversación que aún no la tenían."""
        with self.conectar() as conexion:
            return conexion.execute(
                """
                UPDATE consultas_pendientes
                SET interesado_id = %s
                WHERE conversacion_id = %s
                  AND interesado_id IS NULL
                  AND estado IN ('abierta', 'en_atencion')
                """,
                (interesado_id, conversacion_id),
            ).rowcount
