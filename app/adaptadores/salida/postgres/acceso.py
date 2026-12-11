"""Repositorios del acceso al panel: cuentas, organización, sesiones y enlaces.

Todos reciben la conexión de la unidad de trabajo, así escriben en la misma
transacción. SQL explícito con parámetros (%s): psycopg los envía aparte de la
consulta, lo que impide la inyección de SQL.
"""

from datetime import datetime
from typing import Self

import psycopg

from app.adaptadores.salida.postgres.unidad_de_trabajo import UnidadDeTrabajoPostgres
from app.aplicacion.panel.puertos import Cuenta, CuentaConClave, Unidad
from app.dominio.errores import NoEncontrado
from app.dominio.seguridad import EnlaceGuardado, Finalidad, Rol, SesionGuardada, Usuario

CUENTAS = """
    SELECT u.id, u.nombre, u.correo, r.codigo, u.activo, u.hash_contrasena IS NOT NULL,
           (SELECT min(d.id) FROM departamentos d WHERE d.coordinador_id = u.id),
           (SELECT min(c.id) FROM carreras c WHERE c.responsable_academico_id = u.id),
           coalesce(
               (SELECT string_agg(d.nombre, ', ' ORDER BY d.nombre) FROM departamentos d
                WHERE d.coordinador_id = u.id),
               (SELECT string_agg(c.nombre, ', ' ORDER BY c.nombre) FROM carreras c
                WHERE c.responsable_academico_id = u.id),
               ''),
           u.ultimo_acceso_en
    FROM usuarios u
    JOIN roles r ON r.id = u.rol_id
"""


class CuentasPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    def buscar_por_correo(self, correo: str) -> CuentaConClave | None:
        fila = self.conexion.execute(
            "SELECT id, nombre, correo, hash_contrasena, activo FROM usuarios "
            "WHERE lower(correo) = lower(%s)",
            (correo,),
        ).fetchone()
        return CuentaConClave(*fila) if fila else None

    def buscar(self, usuario_id: int) -> Cuenta | None:
        fila = self.conexion.execute(CUENTAS + " WHERE u.id = %s", (usuario_id,)).fetchone()
        return Cuenta(*fila) if fila else None

    def listar(self) -> list[Cuenta]:
        filas = self.conexion.execute(CUENTAS + " ORDER BY u.activo DESC, r.id, u.nombre").fetchall()
        return [Cuenta(*fila) for fila in filas]

    def existe_correo(self, correo: str, salvo_id: int | None = None) -> bool:
        return self.conexion.execute(
            "SELECT EXISTS (SELECT 1 FROM usuarios WHERE lower(correo) = lower(%s) "
            "AND id IS DISTINCT FROM %s)",
            (correo, salvo_id),
        ).fetchone()[0]

    def contar_administradores_activos(self, salvo_id: int | None = None) -> int:
        return self.conexion.execute(
            "SELECT count(*) FROM usuarios u JOIN roles r ON r.id = u.rol_id "
            "WHERE r.codigo = 'administrador' AND u.activo AND u.id IS DISTINCT FROM %s",
            (salvo_id,),
        ).fetchone()[0]

    def crear(self, nombre: str, correo: str, rol: Rol) -> int:
        return self.conexion.execute(
            "INSERT INTO usuarios (nombre, correo, rol_id) "
            "VALUES (%s, %s, (SELECT id FROM roles WHERE codigo = %s)) RETURNING id",
            (nombre, correo, rol),
        ).fetchone()[0]

    def actualizar(self, usuario_id: int, nombre: str, correo: str | None, rol: Rol) -> None:
        self.conexion.execute(
            "UPDATE usuarios SET nombre = %s, correo = %s, "
            "rol_id = (SELECT id FROM roles WHERE codigo = %s) WHERE id = %s",
            (nombre, correo, rol, usuario_id),
        )

    def cambiar_estado(self, usuario_id: int, activo: bool) -> None:
        self.conexion.execute("UPDATE usuarios SET activo = %s WHERE id = %s", (activo, usuario_id))

    def guardar_contrasena(self, usuario_id: int, hash_contrasena: str) -> None:
        self.conexion.execute(
            "UPDATE usuarios SET hash_contrasena = %s WHERE id = %s", (hash_contrasena, usuario_id)
        )

    def registrar_acceso(self, usuario_id: int, ahora: datetime) -> None:
        self.conexion.execute("UPDATE usuarios SET ultimo_acceso_en = %s WHERE id = %s", (ahora, usuario_id))

    def cargar_usuario(self, usuario_id: int) -> Usuario | None:
        fila = self.conexion.execute(
            """
            SELECT u.id, u.nombre, coalesce(u.correo, ''), r.codigo,
                   array(SELECT p.codigo::text FROM roles_permisos rp
                         JOIN permisos p ON p.id = rp.permiso_id WHERE rp.rol_id = u.rol_id),
                   array(SELECT a.programa_id FROM alcance_programas a WHERE a.usuario_id = u.id)
            FROM usuarios u
            JOIN roles r ON r.id = u.rol_id
            WHERE u.id = %s AND u.activo
            """,
            (usuario_id,),
        ).fetchone()
        if fila is None:
            return None
        id_, nombre, correo, rol, permisos, programas = fila
        return Usuario(id_, nombre, correo, rol, frozenset(permisos), frozenset(programas))


class OrganizacionPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    def _unidades(self, tabla: str, columna: str) -> list[Unidad]:
        # tabla y columna son constantes de este archivo, nunca datos de un formulario.
        filas = self.conexion.execute(
            f"SELECT t.id, t.nombre, t.{columna}, u.nombre FROM {tabla} t "
            f"LEFT JOIN usuarios u ON u.id = t.{columna} ORDER BY t.nombre"
        ).fetchall()
        return [Unidad(*fila) for fila in filas]

    def departamentos(self) -> list[Unidad]:
        return self._unidades("departamentos", "coordinador_id")

    def carreras(self) -> list[Unidad]:
        return self._unidades("carreras", "responsable_academico_id")

    def nombrar_coordinador(self, departamento_id: int, usuario_id: int) -> None:
        cursor = self.conexion.execute(
            "UPDATE departamentos SET coordinador_id = %s WHERE id = %s", (usuario_id, departamento_id)
        )
        if cursor.rowcount != 1:
            raise NoEncontrado("El departamento no existe.")

    def nombrar_responsable(self, carrera_id: int, usuario_id: int) -> None:
        cursor = self.conexion.execute(
            "UPDATE carreras SET responsable_academico_id = %s WHERE id = %s", (usuario_id, carrera_id)
        )
        if cursor.rowcount != 1:
            raise NoEncontrado("La carrera no existe.")

    def quitar_cargos(self, usuario_id: int) -> None:
        self.conexion.execute(
            "UPDATE departamentos SET coordinador_id = NULL WHERE coordinador_id = %s", (usuario_id,)
        )
        self.conexion.execute(
            "UPDATE carreras SET responsable_academico_id = NULL WHERE responsable_academico_id = %s",
            (usuario_id,),
        )

    def quitar_asignaciones(self, usuario_id: int) -> None:
        self.conexion.execute("DELETE FROM asignaciones WHERE usuario_id = %s", (usuario_id,))


class SesionesPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    def crear(self, usuario_id: int, huella: str, creada_en: datetime, expira_en: datetime) -> None:
        self.conexion.execute(
            "INSERT INTO sesiones (usuario_id, hash_token, creada_en, expira_en) VALUES (%s, %s, %s, %s)",
            (usuario_id, huella, creada_en, expira_en),
        )

    def buscar(self, huella: str) -> SesionGuardada | None:
        fila = self.conexion.execute(
            "SELECT usuario_id, creada_en, expira_en, ultimo_uso_en, revocada_en IS NOT NULL "
            "FROM sesiones WHERE hash_token = %s",
            (huella,),
        ).fetchone()
        return SesionGuardada(*fila) if fila else None

    def marcar_uso(self, huella: str, ahora: datetime) -> None:
        self.conexion.execute("UPDATE sesiones SET ultimo_uso_en = %s WHERE hash_token = %s", (ahora, huella))

    def revocar(self, huella: str, ahora: datetime) -> None:
        self.conexion.execute(
            "UPDATE sesiones SET revocada_en = %s WHERE hash_token = %s AND revocada_en IS NULL",
            (ahora, huella),
        )

    def revocar_todas(self, usuario_id: int, ahora: datetime) -> None:
        self.conexion.execute(
            "UPDATE sesiones SET revocada_en = %s WHERE usuario_id = %s AND revocada_en IS NULL",
            (ahora, usuario_id),
        )


class EnlacesPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    def crear(self, usuario_id: int, huella: str, finalidad: Finalidad,
              creado_en: datetime, expira_en: datetime) -> None:
        self.conexion.execute(
            "INSERT INTO tokens_acceso (usuario_id, hash_token, finalidad, creado_en, expira_en) "
            "VALUES (%s, %s, %s, %s, %s)",
            (usuario_id, huella, finalidad, creado_en, expira_en),
        )

    def buscar(self, huella: str) -> EnlaceGuardado | None:
        fila = self.conexion.execute(
            "SELECT usuario_id, finalidad, expira_en, usado_en IS NOT NULL "
            "FROM tokens_acceso WHERE hash_token = %s",
            (huella,),
        ).fetchone()
        return EnlaceGuardado(*fila) if fila else None

    def consumir(self, huella: str, ahora: datetime) -> None:
        # El disparador de la migración 27 rechaza consumir dos veces o un enlace vencido.
        self.conexion.execute("UPDATE tokens_acceso SET usado_en = %s WHERE hash_token = %s", (ahora, huella))

    def anular_pendientes(self, usuario_id: int) -> None:
        self.conexion.execute(
            "DELETE FROM tokens_acceso WHERE usuario_id = %s AND usado_en IS NULL", (usuario_id,)
        )


class UnidadDeTrabajoAccesoPostgres(UnidadDeTrabajoPostgres):
    """La unidad de trabajo con los cuatro repositorios del acceso sobre una misma conexión."""

    cuentas: CuentasPostgres
    organizacion: OrganizacionPostgres
    sesiones: SesionesPostgres
    enlaces: EnlacesPostgres

    def __enter__(self) -> Self:
        super().__enter__()
        self.cuentas = CuentasPostgres(self.conexion)
        self.organizacion = OrganizacionPostgres(self.conexion)
        self.sesiones = SesionesPostgres(self.conexion)
        self.enlaces = EnlacesPostgres(self.conexion)
        return self
