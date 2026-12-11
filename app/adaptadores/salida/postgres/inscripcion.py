"""Perfiles, pasos y requisitos de inscripción: implementa CatalogoInscripcion."""

from psycopg.rows import class_row

from app.adaptadores.salida.postgres.conexion import Conectar
from app.aplicacion.modelos import (
    Adjunto,
    ContactoInstitucional,
    DatosInscripcion,
    DatosTitulacion,
    PlanResumen,
)
from app.dominio.contacto import elegir_contacto
from app.dominio.inscripcion import (
    PERFIL_TITULACION,
    PasoProcedimiento,
    PerfilPostulante,
    RequisitoDocumento,
)


class InscripcionPostgres:
    def __init__(self, conectar: Conectar, url_archivos: str = "/archivos"):
        self.conectar = conectar
        # Prefijo de los enlaces a los archivos que sirve la API (ver http/archivos.py).
        self.url_archivos = url_archivos.rstrip("/")

    def listar_perfiles(self, convocatoria_id: int) -> list[PerfilPostulante]:
        """Los perfiles con los que alguien puede inscribirse a esta versión.

        «Titulación vía diplomado» solo se ofrece si el programa es un diplomado y su
        carrera tiene registrados los pasos de esa titulación (decisión del 09/12/2026):
        hoy, solo la carrera de Ingeniería de Sistemas.
        """
        with self.conectar() as conexion:
            with conexion.cursor(row_factory=class_row(PerfilPostulante)) as cursor:
                return cursor.execute(
                    """
                    SELECT codigo, nombre, descripcion
                    FROM perfiles_postulante
                    WHERE activo AND (codigo <> %s
                       OR EXISTS (
                           SELECT 1
                           FROM convocatorias c
                           JOIN programas p ON p.id = c.programa_id
                           JOIN tipos_programa tp ON tp.id = p.tipo_programa_id
                           JOIN pasos_titulacion_diplomado t ON t.carrera_id = p.carrera_id
                           WHERE c.id = %s AND tp.codigo = 'diplomado'
                       ))
                    ORDER BY orden
                    """,
                    (PERFIL_TITULACION, convocatoria_id),
                ).fetchall()

    def perfiles_activos(self) -> set[str]:
        with self.conectar() as conexion:
            return {codigo for (codigo,) in conexion.execute(
                "SELECT codigo FROM perfiles_postulante WHERE activo").fetchall()}

    def buscar_inscripcion(self, convocatoria_id: int) -> DatosInscripcion | None:
        with self.conectar() as conexion:
            # Los enlaces de inscripción y de las normas son institucionales: la
            # migración 13 impide que una versión tenga los suyos.
            convocatoria = conexion.execute(
                """
                SELECT c.estado_oferta,
                       p.tipo_programa_id,
                       tp.codigo,
                       ca.id,
                       ca.nombre,
                       ca.director_nombre,
                       k.responsable_nombre,
                       k.responsable_telefono,
                       k.coordinador_nombre,
                       k.coordinador_telefono,
                       (SELECT e.url FROM enlaces e
                        WHERE e.tipo = 'formulario_inscripcion' AND e.vigente) AS formulario,
                       (SELECT e.url FROM enlaces e
                        WHERE e.tipo = 'normas_posgrado' AND e.vigente) AS normas
                FROM convocatorias c
                JOIN programas p ON p.id = c.programa_id
                JOIN tipos_programa tp ON tp.id = p.tipo_programa_id
                JOIN contactos_academicos k ON k.programa_id = p.id  -- migración 23
                LEFT JOIN carreras ca ON ca.id = p.carrera_id
                WHERE c.id = %s
                """,
                (convocatoria_id,),
            ).fetchone()

            if convocatoria is None:
                return None
            (estado, tipo_programa_id, tipo_programa, carrera_id, carrera, director, responsable, responsable_telefono,
             coordinador, coordinador_telefono, formulario, normas) = convocatoria

            with conexion.cursor(row_factory=class_row(PasoProcedimiento)) as cursor:
                # Los pasos del tipo de programa, si los hay; si no, los generales
                # (migración 15: gana el más específico).
                pasos = cursor.execute(
                    """
                    SELECT orden, instruccion
                    FROM pasos_inscripcion
                    WHERE tipo_programa_id IS NOT DISTINCT FROM (
                        SELECT max(tipo_programa_id) FROM pasos_inscripcion
                        WHERE tipo_programa_id = %s
                    )
                    ORDER BY orden
                    """,
                    (tipo_programa_id,),
                ).fetchall()
                # Titulación vía diplomado: solo en los programas de tipo diplomado.
                pasos_titulacion = cursor.execute(
                    """
                    SELECT orden, instruccion
                    FROM pasos_titulacion_diplomado
                    WHERE carrera_id = %s AND %s = 'diplomado'
                    ORDER BY orden
                    """,
                    (carrera_id, tipo_programa),
                ).fetchall()

            with conexion.cursor(row_factory=class_row(PlanResumen)) as cursor:
                planes = cursor.execute(
                    """
                    SELECT nombre, pago_inicial, moneda
                    FROM planes_pago
                    WHERE convocatoria_id = %s
                    """,
                    (convocatoria_id,),
                ).fetchall()

            with conexion.cursor(row_factory=class_row(RequisitoDocumento)) as cursor:
                requisitos = cursor.execute(
                    """
                    SELECT documento, detalle, indispensable, plazo_entrega
                    FROM requisitos_inscripcion
                    WHERE tipo_programa_id IS NOT DISTINCT FROM (
                        SELECT max(tipo_programa_id) FROM requisitos_inscripcion
                        WHERE tipo_programa_id = %s
                    )
                    ORDER BY id
                    """,
                    (tipo_programa_id,),
                ).fetchall()

        return DatosInscripcion(
            estado_oferta=estado,
            perfiles=self.listar_perfiles(convocatoria_id),
            pasos=pasos,
            pasos_titulacion=pasos_titulacion,
            planes=planes,
            formulario=formulario,
            carrera=carrera,
            director=director,
            responsable=responsable,
            coordinador=coordinador,
            coordinador_telefono=coordinador_telefono,
            requisitos=requisitos,
            normas=normas,
            contacto=elegir_contacto(carrera, responsable, responsable_telefono,
                                     coordinador, coordinador_telefono),
        )

    def buscar_titulacion(self) -> DatosTitulacion:
        """La guía de titulación vigente y los contactos exclusivos de titulación."""
        with self.conectar() as conexion:
            guia = conexion.execute(
                "SELECT id, titulo, nombre_archivo, tipo_mime, tamano_bytes "
                "FROM archivos WHERE tipo = 'guia_titulacion' AND vigente"
            ).fetchone()
            with conexion.cursor(row_factory=class_row(ContactoInstitucional)) as cursor:
                contactos = cursor.execute(
                    """
                    SELECT ci.nombre, ci.cargo, ci.correo, ci.telefono
                    FROM contactos_institucionales ci
                    JOIN tipos_contacto tc ON tc.id = ci.tipo_contacto_id
                    WHERE tc.codigo = 'titulacion'
                    ORDER BY ci.id  -- en el orden en que se registraron (migración 24)
                    """
                ).fetchall()
        if guia is None:
            return DatosTitulacion(None, contactos)
        archivo_id, titulo, nombre_archivo, tipo_mime, tamano_bytes = guia
        adjunto = Adjunto(titulo, nombre_archivo, tipo_mime, tamano_bytes, f"{self.url_archivos}/{archivo_id}")
        return DatosTitulacion(adjunto, contactos)
