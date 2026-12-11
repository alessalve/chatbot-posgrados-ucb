"""Repositorios de programas y convocatorias para el panel.

Reciben la conexión de la unidad de trabajo, así una operación (por ejemplo,
duplicar una convocatoria con sus módulos y su plan de pago) se guarda entera o no
se guarda. SQL explícito con parámetros (%s).
"""

from typing import Self

import psycopg

from app.adaptadores.salida.postgres.unidad_de_trabajo import UnidadDeTrabajoPostgres
from app.aplicacion.panel.puertos import (
    Convocatoria,
    FilaConvocatoria,
    LugarDePrograma,
    Persona,
    Programa,
    ProgramaConResponsables,
)
from app.dominio.convocatorias import DatosConvocatoria, DatosPrograma
from app.dominio.oferta import EstadoOferta

# Columnas que el formulario edita, en el orden de DatosConvocatoria.
COLUMNAS = ("numero_version", "sede", "modalidad", "descripcion_modalidad", "publico_objetivo",
            "fecha_inicio_programada", "fecha_fin_programada", "horario_general", "objetivo",
            "perfil_egreso", "horas_academicas", "duracion")

# Lo que se copia al duplicar: todo menos la versión, las fechas y el estado.
COPIADAS = ("sede", "modalidad", "descripcion_modalidad", "publico_objetivo", "horario_general",
            "objetivo", "perfil_egreso", "horas_academicas", "duracion")


def valores(datos: DatosConvocatoria) -> tuple:
    return (datos.numero_version, datos.sede, datos.modalidad, datos.descripcion_modalidad,
            datos.publico_objetivo, datos.fecha_inicio, datos.fecha_fin, datos.horario, datos.objetivo,
            datos.perfil_egreso, datos.horas_academicas, datos.duracion)


class ConvocatoriasPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    def listar(self, programas: frozenset[int], programa_id: int | None,
               estado: EstadoOferta | None) -> list[FilaConvocatoria]:
        filas = self.conexion.execute(
            """
            SELECT c.id, c.programa_id, p.nombre, c.numero_version, c.estado_oferta,
                   c.fecha_inicio_programada, c.sede
            FROM convocatorias c
            JOIN programas p ON p.id = c.programa_id
            WHERE c.programa_id = ANY(%(alcance)s)
              AND (%(programa)s::bigint IS NULL OR c.programa_id = %(programa)s)
              AND (%(estado)s::text IS NULL OR c.estado_oferta = %(estado)s)
            ORDER BY p.nombre, c.numero_version DESC
            """,
            {"alcance": list(programas), "programa": programa_id, "estado": estado},
        ).fetchall()
        return [FilaConvocatoria(*fila) for fila in filas]

    def buscar(self, convocatoria_id: int) -> Convocatoria | None:
        fila = self.conexion.execute(
            f"""
            SELECT c.id, c.programa_id, p.nombre, tp.nombre, c.estado_oferta, c.revision,
                   {", ".join("c." + columna for columna in COLUMNAS)},
                   EXISTS (SELECT 1 FROM planes_pago WHERE convocatoria_id = c.id),
                   (SELECT count(*) FROM contenidos_academicos WHERE convocatoria_id = c.id),
                   (SELECT count(*) FROM intereses WHERE convocatoria_id = c.id),
                   (SELECT count(*) FROM inscripciones WHERE convocatoria_id = c.id)
            FROM convocatorias c
            JOIN programas p ON p.id = c.programa_id
            JOIN tipos_programa tp ON tp.id = p.tipo_programa_id
            WHERE c.id = %s
            """,
            (convocatoria_id,),
        ).fetchone()
        if fila is None:
            return None
        id_, programa_id, programa, tipo, estado, revision = fila[:6]
        datos = DatosConvocatoria(*fila[6:6 + len(COLUMNAS)])
        plan, modulos, intereses, inscripciones = fila[6 + len(COLUMNAS):]
        return Convocatoria(id_, programa_id, programa, tipo, estado, revision, datos, plan, modulos,
                            intereses, inscripciones)

    def existe_version(self, programa_id: int, numero_version: int, salvo_id: int | None = None) -> bool:
        return self.conexion.execute(
            "SELECT EXISTS (SELECT 1 FROM convocatorias WHERE programa_id = %s AND numero_version = %s "
            "AND id IS DISTINCT FROM %s)",
            (programa_id, numero_version, salvo_id),
        ).fetchone()[0]

    def siguiente_version(self, programa_id: int) -> int:
        return self.conexion.execute(
            "SELECT coalesce(max(numero_version), 0) + 1 FROM convocatorias WHERE programa_id = %s",
            (programa_id,),
        ).fetchone()[0]

    def ultima_sede(self, programa_id: int) -> str | None:
        fila = self.conexion.execute(
            "SELECT sede FROM convocatorias WHERE programa_id = %s ORDER BY numero_version DESC LIMIT 1",
            (programa_id,),
        ).fetchone()
        return fila[0] if fila else None

    def crear(self, programa_id: int, datos: DatosConvocatoria) -> int:
        # El estado no se envía: la columna nace en 'borrador' (valor por defecto).
        return self.conexion.execute(
            f"INSERT INTO convocatorias (programa_id, {', '.join(COLUMNAS)}) "
            f"VALUES (%s, {', '.join(['%s'] * len(COLUMNAS))}) RETURNING id",
            (programa_id, *valores(datos)),
        ).fetchone()[0]

    def actualizar(self, convocatoria_id: int, revision: int, datos: DatosConvocatoria) -> bool:
        # «AND revision = %s»: si otra persona guardó antes, la revisión ya subió (disparador
        # de la migración 25) y no se actualiza ninguna fila.
        cursor = self.conexion.execute(
            f"UPDATE convocatorias SET {', '.join(c + ' = %s' for c in COLUMNAS)} "
            "WHERE id = %s AND revision = %s",
            (*valores(datos), convocatoria_id, revision),
        )
        return cursor.rowcount == 1

    def cambiar_estado(self, convocatoria_id: int, revision: int, estado: EstadoOferta) -> bool:
        cursor = self.conexion.execute(
            "UPDATE convocatorias SET estado_oferta = %s WHERE id = %s AND revision = %s",
            (estado, convocatoria_id, revision),
        )
        return cursor.rowcount == 1

    def duplicar(self, convocatoria_id: int, numero_version: int) -> int:
        nueva = self.conexion.execute(
            f"INSERT INTO convocatorias (programa_id, numero_version, {', '.join(COPIADAS)}) "
            f"SELECT programa_id, %s, {', '.join(COPIADAS)} FROM convocatorias WHERE id = %s RETURNING id",
            (numero_version, convocatoria_id),
        ).fetchone()[0]
        parametros = {"origen": convocatoria_id, "nueva": nueva}
        self.conexion.execute(
            """
            INSERT INTO contenidos_academicos (convocatoria_id, orden, nombre, descripcion, tipo_contenido_id)
            SELECT %(nueva)s, orden, nombre, descripcion, tipo_contenido_id
            FROM contenidos_academicos WHERE convocatoria_id = %(origen)s
            """,
            parametros,
        )
        # Cada módulo copiado se reconoce por su orden, único dentro de la convocatoria.
        self.conexion.execute(
            """
            INSERT INTO contenidos_docentes (contenido_id, docente_id)
            SELECT n.id, cd.docente_id
            FROM contenidos_docentes cd
            JOIN contenidos_academicos o ON o.id = cd.contenido_id AND o.convocatoria_id = %(origen)s
            JOIN contenidos_academicos n ON n.convocatoria_id = %(nueva)s AND n.orden = o.orden
            """,
            parametros,
        )
        self.conexion.execute(
            """
            INSERT INTO planes_pago (convocatoria_id, nombre, moneda, monto_total, pago_inicial,
                                     requiere_pago_inicial_para_inscripcion, cantidad_cuotas,
                                     monto_cuota, condiciones)
            SELECT %(nueva)s, nombre, moneda, monto_total, pago_inicial,
                   requiere_pago_inicial_para_inscripcion, cantidad_cuotas, monto_cuota, condiciones
            FROM planes_pago WHERE convocatoria_id = %(origen)s
            """,
            parametros,
        )
        return nueva

    def eliminar(self, convocatoria_id: int) -> None:
        # Módulos, plan, archivos y enlaces se borran en cascada. El disparador de la
        # migración 27 rechaza borrar una convocatoria que no esté en borrador.
        self.conexion.execute("DELETE FROM convocatorias WHERE id = %s", (convocatoria_id,))


class ProgramasPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    def listar(self, programas: frozenset[int]) -> list[Programa]:
        filas = self.conexion.execute(
            """
            SELECT p.id, p.nombre, tp.nombre, c.nombre
            FROM programas p
            JOIN tipos_programa tp ON tp.id = p.tipo_programa_id
            LEFT JOIN carreras c ON c.id = p.carrera_id
            WHERE p.id = ANY(%s)
            ORDER BY p.nombre
            """,
            (list(programas),),
        ).fetchall()
        return [Programa(*fila) for fila in filas]

    def tipos(self) -> list[tuple[int, str]]:
        return [tuple(f) for f in self.conexion.execute("SELECT id, nombre FROM tipos_programa ORDER BY id")]

    def lugares_para(self, usuario_id: int) -> list[LugarDePrograma]:
        filas = self.conexion.execute(
            """
            SELECT d.id, NULL::bigint, d.nombre, 0 FROM departamentos d WHERE d.coordinador_id = %(u)s
            UNION
            SELECT c.departamento_id, c.id, c.nombre, 1
            FROM carreras c JOIN departamentos d ON d.id = c.departamento_id
            WHERE d.coordinador_id = %(u)s OR c.responsable_academico_id = %(u)s
            ORDER BY 4, 3
            """,
            {"u": usuario_id},
        ).fetchall()
        return [LugarDePrograma(*fila[:3]) for fila in filas]

    def existe_nombre(self, departamento_id: int, nombre: str) -> bool:
        # Igual que el índice único programas_nombre_unico: sin distinguir mayúsculas.
        return self.conexion.execute(
            "SELECT EXISTS (SELECT 1 FROM programas WHERE departamento_id = %s "
            "AND lower(btrim(nombre)) = lower(btrim(%s)))",
            (departamento_id, nombre),
        ).fetchone()[0]

    def crear(self, departamento_id: int, datos: DatosPrograma) -> int:
        return self.conexion.execute(
            "INSERT INTO programas (nombre, area, departamento_id, carrera_id, tipo_programa_id) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (datos.nombre, datos.area, departamento_id, datos.carrera_id, datos.tipo_programa_id),
        ).fetchone()[0]

    def con_responsables(self, programas: frozenset[int]) -> list[ProgramaConResponsables]:
        filas = self.conexion.execute(
            """
            SELECT p.id, p.nombre, tp.nombre, c.nombre,
                   (SELECT u.nombre FROM usuarios u WHERE u.id = c.responsable_academico_id AND u.activo),
                   coalesce((SELECT json_agg(json_build_array(u.id, u.nombre) ORDER BY u.nombre)
                             FROM asignaciones a JOIN usuarios u ON u.id = a.usuario_id AND u.activo
                             WHERE a.programa_id = p.id), '[]'::json)
            FROM programas p
            JOIN tipos_programa tp ON tp.id = p.tipo_programa_id
            LEFT JOIN carreras c ON c.id = p.carrera_id
            WHERE p.id = ANY(%s)
            ORDER BY p.nombre
            """,
            (list(programas),),
        ).fetchall()
        return [
            ProgramaConResponsables(Programa(id_, nombre, tipo, carrera), responsable,
                                    [Persona(*persona) for persona in asignados])
            for id_, nombre, tipo, carrera, responsable, asignados in filas
        ]

    def responsables_activos(self) -> list[Persona]:
        filas = self.conexion.execute(
            "SELECT u.id, u.nombre FROM usuarios u JOIN roles r ON r.id = u.rol_id "
            "WHERE r.codigo = 'responsable_academico' AND u.activo ORDER BY u.nombre"
        ).fetchall()
        return [Persona(*fila) for fila in filas]

    def asignar(self, usuario_id: int, programa_id: int) -> None:
        # Asignar dos veces no es un error: queda una sola asignación.
        self.conexion.execute(
            "INSERT INTO asignaciones (usuario_id, programa_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (usuario_id, programa_id),
        )

    def quitar_asignacion(self, usuario_id: int, programa_id: int) -> None:
        self.conexion.execute(
            "DELETE FROM asignaciones WHERE usuario_id = %s AND programa_id = %s", (usuario_id, programa_id)
        )


class UnidadDeTrabajoConvocatoriasPostgres(UnidadDeTrabajoPostgres):
    convocatorias: ConvocatoriasPostgres
    programas: ProgramasPostgres

    def __enter__(self) -> Self:
        super().__enter__()
        self.convocatorias = ConvocatoriasPostgres(self.conexion)
        self.programas = ProgramasPostgres(self.conexion)
        return self
