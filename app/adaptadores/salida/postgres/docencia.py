"""Repositorios de la información académica para el panel: módulos de una convocatoria
y docentes. SQL explícito con parámetros (%s), dentro de la transacción de la unidad
de trabajo.

El orden de los módulos es único por convocatoria y la restricción no es diferible:
PostgreSQL la comprueba fila por fila. Por eso reordenar y correr los siguientes se
hace en pasos que nunca repiten un orden (ver `intercambiar` y `eliminar`). Antes de
cambiar el orden se bloquea la fila de la convocatoria (FOR UPDATE): dos personas que
reordenan a la vez esperan su turno en lugar de chocar.
"""

from typing import Self

import psycopg

from app.adaptadores.salida.postgres.convocatorias import ConvocatoriasPostgres
from app.adaptadores.salida.postgres.unidad_de_trabajo import UnidadDeTrabajoPostgres
from app.aplicacion.panel.puertos import Docente, Modulo
from app.dominio.docencia import DatosDocente, DatosModulo

# Para buscar sin distinguir tildes (la extensión unaccent no está instalada).
CON_TILDE, SIN_TILDE = "áéíóúüñ", "aeiouun"


def sin_tildes(columna: str) -> str:
    return f"translate(lower({columna}), '{CON_TILDE}', '{SIN_TILDE}')"


class ModulosPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    CONSULTA = """
        SELECT c.id, c.convocatoria_id, c.orden, t.nombre, c.nombre, c.tipo_contenido_id, c.descripcion,
               coalesce(array_agg(d.id ORDER BY d.nombre_completo) FILTER (WHERE d.id IS NOT NULL), '{{}}'),
               coalesce(array_agg(d.nombre_completo ORDER BY d.nombre_completo)
                        FILTER (WHERE d.id IS NOT NULL), '{{}}')
        FROM contenidos_academicos c
        JOIN tipos_contenido_academico t ON t.id = c.tipo_contenido_id
        LEFT JOIN contenidos_docentes cd ON cd.contenido_id = c.id
        LEFT JOIN docentes d ON d.id = cd.docente_id
        WHERE {condicion}
        GROUP BY c.id, t.nombre
        ORDER BY c.orden
    """

    @staticmethod
    def _modulo(fila) -> Modulo:
        id_, convocatoria_id, orden, tipo, nombre, tipo_id, descripcion, ids, nombres = fila
        return Modulo(id_, convocatoria_id, orden, tipo, DatosModulo(nombre, tipo_id, descripcion, tuple(ids)),
                      list(nombres))

    def listar(self, convocatoria_id: int) -> list[Modulo]:
        filas = self.conexion.execute(self.CONSULTA.format(condicion="c.convocatoria_id = %s"),
                                      (convocatoria_id,)).fetchall()
        return [self._modulo(fila) for fila in filas]

    def buscar(self, modulo_id: int) -> Modulo | None:
        fila = self.conexion.execute(self.CONSULTA.format(condicion="c.id = %s"), (modulo_id,)).fetchone()
        return self._modulo(fila) if fila else None

    def tipos(self) -> list[tuple[int, str]]:
        return [tuple(f) for f in self.conexion.execute(
            "SELECT id, nombre FROM tipos_contenido_academico ORDER BY id").fetchall()]

    def _bloquear(self, convocatoria_id: int) -> None:
        self.conexion.execute("SELECT 1 FROM convocatorias WHERE id = %s FOR UPDATE", (convocatoria_id,))

    def _guardar_docentes(self, modulo_id: int, docentes: tuple[int, ...]) -> None:
        self.conexion.execute("DELETE FROM contenidos_docentes WHERE contenido_id = %s", (modulo_id,))
        for docente_id in docentes:
            self.conexion.execute(
                "INSERT INTO contenidos_docentes (contenido_id, docente_id) VALUES (%s, %s)", (modulo_id, docente_id))

    def agregar(self, convocatoria_id: int, datos: DatosModulo) -> int:
        self._bloquear(convocatoria_id)
        modulo_id = self.conexion.execute(
            """
            INSERT INTO contenidos_academicos (convocatoria_id, orden, nombre, descripcion, tipo_contenido_id)
            SELECT %(c)s, coalesce(max(orden), 0) + 1, %(nombre)s, %(descripcion)s, %(tipo)s
            FROM contenidos_academicos WHERE convocatoria_id = %(c)s
            RETURNING id
            """,
            {"c": convocatoria_id, "nombre": datos.nombre, "descripcion": datos.descripcion, "tipo": datos.tipo_id},
        ).fetchone()[0]
        self._guardar_docentes(modulo_id, datos.docentes)
        return modulo_id

    def actualizar(self, modulo_id: int, datos: DatosModulo) -> None:
        self.conexion.execute(
            "UPDATE contenidos_academicos SET nombre = %s, descripcion = %s, tipo_contenido_id = %s WHERE id = %s",
            (datos.nombre, datos.descripcion, datos.tipo_id, modulo_id),
        )
        self._guardar_docentes(modulo_id, datos.docentes)

    def intercambiar(self, modulo_id: int, otro_id: int) -> None:
        [(convocatoria_id,)] = self.conexion.execute(
            "SELECT convocatoria_id FROM contenidos_academicos WHERE id = %s", (modulo_id,)).fetchall()
        self._bloquear(convocatoria_id)
        ordenes = dict(self.conexion.execute(
            "SELECT id, orden FROM contenidos_academicos WHERE id IN (%s, %s) AND convocatoria_id = %s",
            (modulo_id, otro_id, convocatoria_id)).fetchall())
        # Tres pasos: el primero pasa a un orden libre (después del último) para no repetir.
        self.conexion.execute(
            "UPDATE contenidos_academicos SET orden = (SELECT max(orden) + 1 FROM contenidos_academicos "
            "WHERE convocatoria_id = %s) WHERE id = %s", (convocatoria_id, modulo_id))
        self.conexion.execute("UPDATE contenidos_academicos SET orden = %s WHERE id = %s",
                              (ordenes[modulo_id], otro_id))
        self.conexion.execute("UPDATE contenidos_academicos SET orden = %s WHERE id = %s",
                              (ordenes[otro_id], modulo_id))

    def eliminar(self, modulo_id: int) -> None:
        fila = self.conexion.execute(
            "SELECT convocatoria_id, orden FROM contenidos_academicos WHERE id = %s", (modulo_id,)).fetchone()
        if fila is None:
            return
        convocatoria_id, orden = fila
        self._bloquear(convocatoria_id)
        # Sus docentes se borran en cascada (contenidos_docentes ON DELETE CASCADE).
        self.conexion.execute("DELETE FROM contenidos_academicos WHERE id = %s", (modulo_id,))
        # Correr los siguientes un lugar en dos pasos: primero lejos (sin chocar entre
        # ellos ni con los demás) y después a su lugar definitivo.
        self.conexion.execute(
            "UPDATE contenidos_academicos SET orden = orden + 1000000 WHERE convocatoria_id = %s AND orden > %s",
            (convocatoria_id, orden))
        self.conexion.execute(
            "UPDATE contenidos_academicos SET orden = orden - 1000001 WHERE convocatoria_id = %s AND orden > 1000000",
            (convocatoria_id,))


class DocentesPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    CONSULTA = """
        SELECT d.id, d.nombre_completo, d.grado_academico, d.telefono,
               coalesce(array_agg(p.nombre || ' · versión ' || c.numero_version || ' · ' || m.nombre
                                  ORDER BY p.nombre, c.numero_version, m.orden)
                        FILTER (WHERE m.id IS NOT NULL), '{{}}')
        FROM docentes d
        LEFT JOIN contenidos_docentes cd ON cd.docente_id = d.id
        LEFT JOIN contenidos_academicos m ON m.id = cd.contenido_id
        LEFT JOIN convocatorias c ON c.id = m.convocatoria_id
        LEFT JOIN programas p ON p.id = c.programa_id
        WHERE {condicion}
        GROUP BY d.id
        ORDER BY d.nombre_completo
    """

    @staticmethod
    def _docente(fila) -> Docente:
        id_, nombre, grado, telefono, modulos = fila
        return Docente(id_, DatosDocente(nombre, grado, telefono), list(modulos))

    def listar(self, busqueda: str | None) -> list[Docente]:
        if busqueda is None:
            filas = self.conexion.execute(self.CONSULTA.format(condicion="true")).fetchall()
        else:
            # Los comodines de LIKE que escriba la persona se buscan como texto.
            patron = "%" + busqueda.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            filas = self.conexion.execute(
                self.CONSULTA.format(condicion=f"{sin_tildes('d.nombre_completo')} LIKE {sin_tildes('%s')}"),
                (patron,)).fetchall()
        return [self._docente(fila) for fila in filas]

    def buscar(self, docente_id: int) -> Docente | None:
        fila = self.conexion.execute(self.CONSULTA.format(condicion="d.id = %s"), (docente_id,)).fetchone()
        return self._docente(fila) if fila else None

    def existe_nombre(self, nombre: str, salvo_id: int | None = None) -> bool:
        return self.conexion.execute(
            "SELECT EXISTS (SELECT 1 FROM docentes WHERE lower(btrim(nombre_completo)) = lower(%s) "
            "AND id IS DISTINCT FROM %s)", (nombre, salvo_id)).fetchone()[0]

    def existentes(self, ids: tuple[int, ...]) -> set[int]:
        if not ids:
            return set()
        return {f[0] for f in self.conexion.execute(
            "SELECT id FROM docentes WHERE id = ANY(%s)", (list(ids),)).fetchall()}

    def crear(self, datos: DatosDocente) -> int:
        return self.conexion.execute(
            "INSERT INTO docentes (nombre_completo, grado_academico, telefono) VALUES (%s, %s, %s) RETURNING id",
            (datos.nombre_completo, datos.grado_academico, datos.telefono)).fetchone()[0]

    def actualizar(self, docente_id: int, datos: DatosDocente) -> None:
        self.conexion.execute(
            "UPDATE docentes SET nombre_completo = %s, grado_academico = %s, telefono = %s WHERE id = %s",
            (datos.nombre_completo, datos.grado_academico, datos.telefono, docente_id))

    def eliminar(self, docente_id: int) -> None:
        # Si dicta algún módulo, la clave foránea lo impide (sin cascada): última barrera.
        self.conexion.execute("DELETE FROM docentes WHERE id = %s", (docente_id,))


class UnidadDeTrabajoAcademicoPostgres(UnidadDeTrabajoPostgres):
    convocatorias: ConvocatoriasPostgres
    modulos: ModulosPostgres
    docentes: DocentesPostgres

    def __enter__(self) -> Self:
        super().__enter__()
        self.convocatorias = ConvocatoriasPostgres(self.conexion)
        self.modulos = ModulosPostgres(self.conexion)
        self.docentes = DocentesPostgres(self.conexion)
        return self
