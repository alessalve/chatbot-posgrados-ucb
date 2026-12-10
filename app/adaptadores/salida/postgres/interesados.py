"""Interesados e intereses: implementa RegistroInteresados."""

from typing import Literal

from app.adaptadores.salida.postgres.conexion import Conectar


class InteresadosPostgres:
    def __init__(self, conectar: Conectar):
        self.conectar = conectar

    def guardar_contacto(self, nombres: str, telefono: str, canal: str) -> int:
        """Registra a la persona o, si su número ya existe, actualiza su nombre.

        Dejar los datos en el chat es aceptar que la registren para darle seguimiento
        (decisión del 30/11/2026), así que también se guarda ese consentimiento. Si lo
        había retirado y vuelve a dejar sus datos, se renueva.

        La revisión y actualizado_en los mantiene la base (migración 25); solo cambian
        si el nombre es distinto."""
        with self.conectar() as conexion:
            fila = conexion.execute(
                """
                INSERT INTO interesados (nombres, telefono, canal_origen)
                VALUES (%s, %s, %s)
                ON CONFLICT (telefono) DO UPDATE
                SET nombres = EXCLUDED.nombres
                WHERE interesados.nombres IS DISTINCT FROM EXCLUDED.nombres
                RETURNING id
                """,
                (nombres, telefono, canal),
            ).fetchone()
            if fila is None:  # ya existía con el mismo nombre: no se tocó la fila
                fila = conexion.execute("SELECT id FROM interesados WHERE telefono = %s", (telefono,)).fetchone()
            (interesado_id,) = fila
            conexion.execute(
                """
                INSERT INTO consentimientos_contacto (interesado_id, finalidad, origen)
                VALUES (%s, 'seguimiento', 'chat')
                ON CONFLICT (interesado_id, finalidad) DO UPDATE
                SET otorgado_en = now(), retirado_en = NULL, origen = 'chat'
                WHERE consentimientos_contacto.retirado_en IS NOT NULL
                """,
                (interesado_id,),
            )
            return interesado_id

    def registrar_interes(
        self,
        interesado_id: int,
        convocatoria_id: int,
        perfil: str | None,
        momento: Literal["actual", "futura"],
    ) -> None:
        """Interés en la versión actual (se guarda la convocatoria) o en una versión
        futura del mismo programa (se guarda el programa), migración 25. Son dos
        intereses distintos: cada uno se registra una sola vez. Si se repite, se
        actualiza el perfil y se reactiva si estaba descartado; si no cambia nada, no
        se toca la fila."""
        columna, valor = (
            ("convocatoria_id", "%s")
            if momento == "actual"
            else ("programa_futuro_id", "(SELECT programa_id FROM convocatorias WHERE id = %s)")
        )
        with self.conectar() as conexion:
            conexion.execute(
                f"""
                INSERT INTO intereses (interesado_id, {columna}, perfil_id)
                VALUES (%s, {valor}, (SELECT id FROM perfiles_postulante WHERE codigo = %s))
                ON CONFLICT ({columna}, interesado_id) WHERE {columna} IS NOT NULL
                DO UPDATE SET perfil_id = coalesce(EXCLUDED.perfil_id, intereses.perfil_id),
                              estado = CASE WHEN intereses.estado = 'descartado' THEN 'nuevo'
                                            ELSE intereses.estado END
                WHERE (intereses.perfil_id, intereses.estado)
                      IS DISTINCT FROM
                      (coalesce(EXCLUDED.perfil_id, intereses.perfil_id),
                       CASE WHEN intereses.estado = 'descartado' THEN 'nuevo' ELSE intereses.estado END)
                """,
                (interesado_id, convocatoria_id, perfil),
            )
