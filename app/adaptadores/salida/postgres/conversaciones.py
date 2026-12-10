"""Conversaciones y mensajes: implementa RegistroConversaciones."""

from typing import Literal

from psycopg.rows import dict_row

from app.adaptadores.salida.postgres.conexion import Conectar
from app.dominio.conversacion import VIGENCIA_CONTEXTO, Conversacion


class RegistroConversacionesPostgres:
    def __init__(self, conectar: Conectar):
        self.conectar = conectar

    def abrir(self, canal: str, identificador: str) -> Conversacion:
        """Devuelve la conversación abierta de esa persona en ese canal, o crea una."""
        with self.conectar() as conexion:
            conexion.execute(
                """
                INSERT INTO conversaciones (canal, identificador_externo)
                VALUES (%s, %s)
                ON CONFLICT (canal, identificador_externo) WHERE cerrada_en IS NULL
                DO NOTHING
                """,
                (canal, identificador),
            )
            # La hora la pone la base (now()), igual que al guardar ultimo_mensaje_en.
            with conexion.cursor(row_factory=dict_row) as cursor:
                fila = cursor.execute(
                    """
                    SELECT id, convocatoria_id,
                           (SELECT codigo FROM perfiles_postulante WHERE id = perfil_id) AS perfil,
                           pendiente,
                           temas_pendientes, texto_pendiente, canal,
                           identificador_externo AS identificador, interesado_id,
                           mensajes_en_contexto,
                           ultimo_mensaje_en < now() - %s AS contexto_vencido
                    FROM conversaciones
                    WHERE canal = %s AND identificador_externo = %s AND cerrada_en IS NULL
                    """,
                    (VIGENCIA_CONTEXTO, canal, identificador),
                ).fetchone()
        vencido = fila.pop("contexto_vencido")
        conversacion = Conversacion(**fila)
        if vencido:
            # Queda guardado en la base con el actualizar() del mismo mensaje.
            conversacion.olvidar_contexto()
        return conversacion

    def actualizar(self, conversacion: Conversacion) -> None:
        with self.conectar() as conexion:
            conexion.execute(
                """
                UPDATE conversaciones
                SET convocatoria_id = %s,
                    perfil_id = (SELECT id FROM perfiles_postulante WHERE codigo = %s),
                    pendiente = %s,
                    temas_pendientes = %s, texto_pendiente = %s,
                    interesado_id = %s, mensajes_en_contexto = %s,
                    ultimo_mensaje_en = now()
                WHERE id = %s
                """,
                (
                    conversacion.convocatoria_id,
                    conversacion.perfil,
                    conversacion.pendiente,
                    conversacion.temas_pendientes,
                    conversacion.texto_pendiente,
                    conversacion.interesado_id,
                    conversacion.mensajes_en_contexto,
                    conversacion.id,
                ),
            )

    def guardar_mensaje(
        self,
        conversacion_id: int,
        direccion: Literal["entrante", "saliente"],
        texto: str,
        *,
        convocatoria_id: int | None = None,
        temas: list[str] | None = None,
        estado_respuesta: str | None = None,
        duracion_ms: int | None = None,
    ) -> int:
        with self.conectar() as conexion:
            (mensaje_id,) = conexion.execute(
                """
                INSERT INTO mensajes (conversacion_id, direccion, texto, convocatoria_id,
                                      temas, estado_respuesta, duracion_ms)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    conversacion_id,
                    direccion,
                    texto,
                    convocatoria_id,
                    temas or [],
                    estado_respuesta,
                    duracion_ms,
                ),
            ).fetchone()
            return mensaje_id

    def valorar(
        self,
        canal: str,
        identificador: str,
        mensaje_id: int,
        valoracion: Literal["correcta", "incorrecta"],
        comentario: str | None,
    ) -> bool:
        """Guarda la valoración solo si el mensaje es una respuesta del chatbot
        en una conversación de esa misma sesión."""
        with self.conectar() as conexion:
            fila = conexion.execute(
                """
                UPDATE mensajes m
                SET valoracion = %s, comentario_valoracion = %s
                FROM conversaciones c
                WHERE m.id = %s
                  AND m.conversacion_id = c.id
                  AND m.direccion = 'saliente'
                  AND m.texto IS NOT NULL  -- un mensaje depurado ya no se valora
                  AND c.canal = %s
                  AND c.identificador_externo = %s
                RETURNING m.id
                """,
                (valoracion, comentario, mensaje_id, canal, identificador),
            ).fetchone()
            return fila is not None

    def depurar(self) -> None:
        """Aplica la política de retención (migración 26): a los 30 días se borra el
        texto de los mensajes y lo que identifica a la persona; quedan las métricas."""
        with self.conectar() as conexion:
            conexion.execute("CALL depurar_conversaciones()")

    def depurar_accesos(self) -> None:
        with self.conectar() as conexion:
            conexion.execute("CALL depurar_accesos()")
