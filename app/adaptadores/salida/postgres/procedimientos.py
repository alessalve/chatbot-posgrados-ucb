"""Repositorios de la inscripción y la titulación para el panel: pasos, requisitos,
perfiles de postulante y contactos institucionales. SQL explícito con parámetros (%s),
dentro de la transacción de la unidad de trabajo.

Las reglas de la base siguen como última barrera: marcadores conocidos y orden único en
los pasos, documento único y plazo solo en los no indispensables, nombre, código y orden
únicos en los perfiles, al menos un medio en cada contacto.
"""

from typing import Self

import psycopg

from app.adaptadores.salida.postgres.unidad_de_trabajo import UnidadDeTrabajoPostgres
from app.aplicacion.panel.puertos import ContactoGuardado, PasoGuardado, PerfilGuardado, RequisitoGuardado
from app.dominio.procedimientos import DatosContacto, DatosPaso, DatosPerfil, DatosRequisito


class PasosPostgres:
    """Los pasos de inscripción y los de titulación tienen la misma forma; cambian la
    tabla y la columna de su alcance (nombres fijos de este módulo, nunca del usuario)."""

    def __init__(self, conexion: psycopg.Connection, tabla: str, alcance: str):
        self.conexion = conexion
        self.tabla = tabla
        self.alcance = alcance

    def _sql(self, plantilla: str) -> str:
        return plantilla.format(tabla=self.tabla, alcance=self.alcance)

    @staticmethod
    def _paso(fila) -> PasoGuardado:
        id_, alcance, orden, instruccion = fila
        return PasoGuardado(id_, alcance, DatosPaso(orden, instruccion))

    def listar(self, alcance: int | None) -> list[PasoGuardado]:
        return [self._paso(f) for f in self.conexion.execute(self._sql(
            "SELECT id, {alcance}, orden, instruccion FROM {tabla} "
            "WHERE {alcance} IS NOT DISTINCT FROM %s ORDER BY orden"), (alcance,)).fetchall()]

    def buscar(self, paso_id: int) -> PasoGuardado | None:
        fila = self.conexion.execute(self._sql(
            "SELECT id, {alcance}, orden, instruccion FROM {tabla} WHERE id = %s"), (paso_id,)).fetchone()
        return self._paso(fila) if fila else None

    def existe_orden(self, alcance: int | None, orden: int, salvo_id: int | None = None) -> bool:
        return self.conexion.execute(self._sql(
            "SELECT EXISTS (SELECT 1 FROM {tabla} WHERE {alcance} IS NOT DISTINCT FROM %s AND orden = %s "
            "AND id IS DISTINCT FROM %s)"), (alcance, orden, salvo_id)).fetchone()[0]

    def crear(self, alcance: int | None, datos: DatosPaso) -> int:
        return self.conexion.execute(self._sql(
            "INSERT INTO {tabla} ({alcance}, orden, instruccion) VALUES (%s, %s, %s) RETURNING id"),
            (alcance, datos.orden, datos.instruccion)).fetchone()[0]

    def actualizar(self, paso_id: int, datos: DatosPaso) -> None:
        self.conexion.execute(self._sql("UPDATE {tabla} SET orden = %s, instruccion = %s WHERE id = %s"),
                              (datos.orden, datos.instruccion, paso_id))

    def eliminar(self, paso_id: int) -> None:
        # Los demás conservan su número: se intercalan con los de titulación por él.
        self.conexion.execute(self._sql("DELETE FROM {tabla} WHERE id = %s"), (paso_id,))


class RequisitosPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    CONSULTA = """
        SELECT id, tipo_programa_id, documento, detalle, plazo_entrega, indispensable, archivo_id
        FROM requisitos_inscripcion
        WHERE {condicion}
        ORDER BY id
    """

    @staticmethod
    def _requisito(fila) -> RequisitoGuardado:
        id_, tipo, documento, detalle, plazo, indispensable, archivo_id = fila
        return RequisitoGuardado(id_, tipo, DatosRequisito(documento, detalle, plazo, indispensable, archivo_id))

    def listar(self, tipo_programa_id: int | None) -> list[RequisitoGuardado]:
        return [self._requisito(f) for f in self.conexion.execute(
            self.CONSULTA.format(condicion="tipo_programa_id IS NOT DISTINCT FROM %s"),
            (tipo_programa_id,)).fetchall()]

    def buscar(self, requisito_id: int) -> RequisitoGuardado | None:
        fila = self.conexion.execute(self.CONSULTA.format(condicion="id = %s"), (requisito_id,)).fetchone()
        return self._requisito(fila) if fila else None

    def existe_documento(self, tipo_programa_id: int | None, documento: str, salvo_id: int | None = None) -> bool:
        # La misma comparación que el índice requisitos_inscripcion_unico.
        return self.conexion.execute(
            "SELECT EXISTS (SELECT 1 FROM requisitos_inscripcion WHERE tipo_programa_id IS NOT DISTINCT FROM %s "
            "AND lower(btrim(documento)) = lower(btrim(%s)) AND id IS DISTINCT FROM %s)",
            (tipo_programa_id, documento, salvo_id)).fetchone()[0]

    def crear(self, tipo_programa_id: int | None, datos: DatosRequisito) -> int:
        return self.conexion.execute(
            "INSERT INTO requisitos_inscripcion (tipo_programa_id, documento, detalle, plazo_entrega, indispensable, "
            "archivo_id) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (tipo_programa_id, datos.documento, datos.detalle, datos.plazo_entrega, datos.indispensable,
             datos.archivo_id)).fetchone()[0]

    def actualizar(self, requisito_id: int, datos: DatosRequisito) -> None:
        self.conexion.execute(
            "UPDATE requisitos_inscripcion SET documento = %s, detalle = %s, plazo_entrega = %s, indispensable = %s, "
            "archivo_id = %s WHERE id = %s",
            (datos.documento, datos.detalle, datos.plazo_entrega, datos.indispensable, datos.archivo_id, requisito_id))

    def eliminar(self, requisito_id: int) -> None:
        self.conexion.execute("DELETE FROM requisitos_inscripcion WHERE id = %s", (requisito_id,))


class PerfilesPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    CONSULTA = "SELECT id, codigo, nombre, descripcion, orden, activo FROM perfiles_postulante {condicion}"

    @staticmethod
    def _perfil(fila) -> PerfilGuardado:
        id_, codigo, nombre, descripcion, orden, activo = fila
        return PerfilGuardado(id_, codigo, DatosPerfil(nombre, descripcion), orden, activo)

    def _bloquear(self) -> None:
        """El orden es único y no diferible: quien lo cambia espera a los demás."""
        self.conexion.execute("SELECT id FROM perfiles_postulante ORDER BY id FOR UPDATE")

    def listar(self) -> list[PerfilGuardado]:
        return [self._perfil(f) for f in self.conexion.execute(
            self.CONSULTA.format(condicion="ORDER BY orden")).fetchall()]

    def buscar(self, perfil_id: int) -> PerfilGuardado | None:
        fila = self.conexion.execute(self.CONSULTA.format(condicion="WHERE id = %s"), (perfil_id,)).fetchone()
        return self._perfil(fila) if fila else None

    def existe_nombre(self, nombre: str, salvo_id: int | None = None) -> bool:
        return self.conexion.execute(
            "SELECT EXISTS (SELECT 1 FROM perfiles_postulante WHERE lower(btrim(nombre)) = lower(btrim(%s)) "
            "AND id IS DISTINCT FROM %s)", (nombre, salvo_id)).fetchone()[0]

    def existe_codigo(self, codigo: str) -> bool:
        return self.conexion.execute(
            "SELECT EXISTS (SELECT 1 FROM perfiles_postulante WHERE codigo = %s)", (codigo,)).fetchone()[0]

    def crear(self, codigo: str, datos: DatosPerfil) -> int:
        self._bloquear()
        return self.conexion.execute(
            "INSERT INTO perfiles_postulante (codigo, nombre, descripcion, orden) "
            "SELECT %s, %s, %s, coalesce(max(orden), 0) + 1 FROM perfiles_postulante RETURNING id",
            (codigo, datos.nombre, datos.descripcion)).fetchone()[0]

    def actualizar(self, perfil_id: int, datos: DatosPerfil) -> None:
        self.conexion.execute("UPDATE perfiles_postulante SET nombre = %s, descripcion = %s WHERE id = %s",
                              (datos.nombre, datos.descripcion, perfil_id))

    def activar(self, perfil_id: int, activo: bool) -> None:
        self.conexion.execute("UPDATE perfiles_postulante SET activo = %s WHERE id = %s", (activo, perfil_id))

    def intercambiar(self, perfil_id: int, otro_id: int) -> None:
        self._bloquear()
        ordenes = dict(self.conexion.execute(
            "SELECT id, orden FROM perfiles_postulante WHERE id IN (%s, %s)", (perfil_id, otro_id)).fetchall())
        # Tres pasos, como los módulos: el primero pasa a un orden libre para no repetir.
        self.conexion.execute(
            "UPDATE perfiles_postulante SET orden = (SELECT max(orden) + 1 FROM perfiles_postulante) WHERE id = %s",
            (perfil_id,))
        self.conexion.execute("UPDATE perfiles_postulante SET orden = %s WHERE id = %s", (ordenes[perfil_id], otro_id))
        self.conexion.execute("UPDATE perfiles_postulante SET orden = %s WHERE id = %s", (ordenes[otro_id], perfil_id))


class ContactosPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    # Mismo orden que el chat: en el orden en que se registraron (migración 24).
    CONSULTA = """
        SELECT ci.id, ci.tipo_contacto_id, ci.nombre, ci.cargo, ci.correo, ci.telefono, tc.nombre
        FROM contactos_institucionales ci
        JOIN tipos_contacto tc ON tc.id = ci.tipo_contacto_id
        {condicion}
        ORDER BY tc.id, ci.id
    """

    @staticmethod
    def _contacto(fila) -> ContactoGuardado:
        id_, tipo, nombre, cargo, correo, telefono, tema = fila
        return ContactoGuardado(id_, DatosContacto(tipo, nombre, cargo, correo, telefono), tema)

    def listar(self) -> list[ContactoGuardado]:
        return [self._contacto(f) for f in self.conexion.execute(self.CONSULTA.format(condicion="")).fetchall()]

    def buscar(self, contacto_id: int) -> ContactoGuardado | None:
        fila = self.conexion.execute(self.CONSULTA.format(condicion="WHERE ci.id = %s"), (contacto_id,)).fetchone()
        return self._contacto(fila) if fila else None

    def temas(self) -> list[tuple[int, str]]:
        return [tuple(f) for f in self.conexion.execute("SELECT id, nombre FROM tipos_contacto ORDER BY id").fetchall()]

    def crear(self, datos: DatosContacto) -> int:
        return self.conexion.execute(
            "INSERT INTO contactos_institucionales (tipo_contacto_id, nombre, cargo, correo, telefono) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (datos.tipo_id, datos.nombre, datos.cargo, datos.correo, datos.telefono)).fetchone()[0]

    def actualizar(self, contacto_id: int, datos: DatosContacto) -> None:
        self.conexion.execute(
            "UPDATE contactos_institucionales SET tipo_contacto_id = %s, nombre = %s, cargo = %s, correo = %s, "
            "telefono = %s WHERE id = %s",
            (datos.tipo_id, datos.nombre, datos.cargo, datos.correo, datos.telefono, contacto_id))

    def eliminar(self, contacto_id: int) -> None:
        self.conexion.execute("DELETE FROM contactos_institucionales WHERE id = %s", (contacto_id,))


class CatalogosInscripcionPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    def tipos_programa(self) -> list[tuple[int, str]]:
        return [tuple(f) for f in self.conexion.execute("SELECT id, nombre FROM tipos_programa ORDER BY id").fetchall()]

    def tipo_diplomado(self) -> int | None:
        fila = self.conexion.execute("SELECT id FROM tipos_programa WHERE codigo = 'diplomado'").fetchone()
        return fila[0] if fila else None

    def carreras(self) -> list[tuple[int, str]]:
        return [tuple(f) for f in self.conexion.execute("SELECT id, nombre FROM carreras ORDER BY id").fetchall()]

    def plantillas(self) -> list[tuple[int, str]]:
        return [tuple(f) for f in self.conexion.execute(
            "SELECT id, titulo FROM archivos WHERE tipo = 'plantilla' AND vigente ORDER BY titulo, id").fetchall()]


class UnidadDeTrabajoInscripcionPostgres(UnidadDeTrabajoPostgres):
    pasos_inscripcion: PasosPostgres
    pasos_titulacion: PasosPostgres
    requisitos: RequisitosPostgres
    perfiles: PerfilesPostgres
    contactos: ContactosPostgres
    catalogos: CatalogosInscripcionPostgres

    def __enter__(self) -> Self:
        super().__enter__()
        self.pasos_inscripcion = PasosPostgres(self.conexion, "pasos_inscripcion", "tipo_programa_id")
        self.pasos_titulacion = PasosPostgres(self.conexion, "pasos_titulacion_diplomado", "carrera_id")
        self.requisitos = RequisitosPostgres(self.conexion)
        self.perfiles = PerfilesPostgres(self.conexion)
        self.contactos = ContactosPostgres(self.conexion)
        self.catalogos = CatalogosInscripcionPostgres(self.conexion)
        return self
