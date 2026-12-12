"""Archivos y enlaces.

- ArchivosPostgres: lo que entrega la ruta pública /archivos/{id} (implementa
  CatalogoArchivos, para el chat).
- Repositorios del panel (etapa 6): archivos, enlaces y su unidad de trabajo. SQL
  explícito con parámetros (%s), dentro de la transacción de la unidad de trabajo.

Las reglas de la base siguen como última barrera: tipo y formato (migración 29), un
solo brochure, afiche y guía vigentes, la misma huella no se repite en un lugar, el QR
de un medio de pago es un archivo qr_pago, el grupo es una invitación de WhatsApp.
"""

from typing import Self

import psycopg

from app.adaptadores.salida.postgres.conexion import Conectar
from app.adaptadores.salida.postgres.convocatorias import ConvocatoriasPostgres
from app.adaptadores.salida.postgres.pagos import MediosPagoPostgres
from app.adaptadores.salida.postgres.unidad_de_trabajo import UnidadDeTrabajoPostgres
from app.aplicacion.panel.puertos import ArchivoGuardado, EnlaceRegistrado
from app.dominio.archivos import ArchivoValidado, TipoArchivo, TipoEnlace

# Se entregan a cualquiera que tenga el enlace, si están vigentes. La plantilla se
# agregó en la etapa 6 (el chat la adjunta con su requisito).
TIPOS_PUBLICOS = ("guia_titulacion", "brochure", "afiche", "documento_informativo", "plantilla")


class ArchivosPostgres:
    def __init__(self, conectar: Conectar):
        self.conectar = conectar

    def buscar_archivo(self, archivo_id: int) -> tuple[str, str, str] | None:
        """El QR de pago solo se entrega mientras su medio de pago esté habilitado: es lo
        que el chat envía al responder las formas de pago (etapa 6)."""
        with self.conectar() as conexion:
            return conexion.execute(
                """
                SELECT nombre_archivo, tipo_mime, ruta_almacenamiento
                FROM archivos a
                WHERE a.id = %s AND a.vigente
                  AND (a.tipo = ANY(%s)
                       OR (a.tipo = 'qr_pago' AND EXISTS (
                           SELECT 1 FROM medios_pago m WHERE m.archivo_id = a.id AND m.habilitado)))
                """,
                (archivo_id, list(TIPOS_PUBLICOS)),
            ).fetchone()


# --- Panel ---------------------------------------------------------------------------------------


class ArchivosPanelPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    CONSULTA = """
        SELECT id, convocatoria_id, tipo, titulo, nombre_archivo, tipo_mime, tamano_bytes, hash_sha256,
               ruta_almacenamiento, vigente, subido_en
        FROM archivos
        WHERE {condicion}
        ORDER BY subido_en DESC, id DESC
    """

    def _lista(self, condicion: str, parametros: tuple) -> list[ArchivoGuardado]:
        return [ArchivoGuardado(*f) for f in self.conexion.execute(
            self.CONSULTA.format(condicion=condicion), parametros).fetchall()]

    def listar(self, convocatoria_id: int | None) -> list[ArchivoGuardado]:
        return self._lista("convocatoria_id IS NOT DISTINCT FROM %s", (convocatoria_id,))

    def buscar(self, archivo_id: int) -> ArchivoGuardado | None:
        return next(iter(self._lista("id = %s", (archivo_id,))), None)

    def buscar_por_hash(self, convocatoria_id: int | None, hash_sha256: str) -> ArchivoGuardado | None:
        # La misma comparación que el UNIQUE (convocatoria_id, hash_sha256) NULLS NOT DISTINCT.
        return next(iter(self._lista("convocatoria_id IS NOT DISTINCT FROM %s AND hash_sha256 = %s",
                                     (convocatoria_id, hash_sha256))), None)

    def vigentes(self, convocatoria_id: int | None, tipo: TipoArchivo) -> list[ArchivoGuardado]:
        return self._lista("convocatoria_id IS NOT DISTINCT FROM %s AND tipo = %s AND vigente",
                           (convocatoria_id, tipo))

    def crear(self, convocatoria_id: int | None, archivo: ArchivoValidado, ruta: str) -> int:
        return self.conexion.execute(
            "INSERT INTO archivos (convocatoria_id, tipo, titulo, nombre_archivo, tipo_mime, tamano_bytes, "
            "hash_sha256, ruta_almacenamiento) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (convocatoria_id, archivo.tipo, archivo.titulo, archivo.nombre_archivo, archivo.tipo_mime,
             archivo.tamano_bytes, archivo.hash_sha256, ruta)).fetchone()[0]

    def retirar(self, archivo_id: int) -> None:
        self.conexion.execute("UPDATE archivos SET vigente = false WHERE id = %s", (archivo_id,))

    def reactivar(self, archivo_id: int, titulo: str) -> None:
        self.conexion.execute("UPDATE archivos SET vigente = true, titulo = %s WHERE id = %s", (titulo, archivo_id))

    def trasladar_referencias(self, anterior_id: int, nuevo_id: int) -> None:
        self.conexion.execute("UPDATE requisitos_inscripcion SET archivo_id = %s WHERE archivo_id = %s",
                              (nuevo_id, anterior_id))
        self.conexion.execute("UPDATE medios_pago SET archivo_id = %s WHERE archivo_id = %s",
                              (nuevo_id, anterior_id))

    def requisitos_que_usan(self, archivo_id: int) -> list[str]:
        return [d for (d,) in self.conexion.execute(
            "SELECT documento FROM requisitos_inscripcion WHERE archivo_id = %s ORDER BY id",
            (archivo_id,)).fetchall()]

    def medios_que_usan(self, archivo_id: int) -> list[int]:
        return [i for (i,) in self.conexion.execute(
            "SELECT id FROM medios_pago WHERE archivo_id = %s ORDER BY id", (archivo_id,)).fetchall()]


class EnlacesWebPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    def vigente(self, convocatoria_id: int | None, tipo: TipoEnlace) -> EnlaceRegistrado | None:
        fila = self.conexion.execute(
            "SELECT id, convocatoria_id, tipo, url, vigente FROM enlaces "
            "WHERE convocatoria_id IS NOT DISTINCT FROM %s AND tipo = %s AND vigente",
            (convocatoria_id, tipo)).fetchone()
        return EnlaceRegistrado(*fila) if fila else None

    def crear(self, convocatoria_id: int | None, tipo: TipoEnlace, url: str) -> int:
        return self.conexion.execute(
            "INSERT INTO enlaces (convocatoria_id, tipo, url) VALUES (%s, %s, %s) RETURNING id",
            (convocatoria_id, tipo, url)).fetchone()[0]

    def retirar(self, enlace_id: int) -> None:
        self.conexion.execute("UPDATE enlaces SET vigente = false WHERE id = %s", (enlace_id,))


class UnidadDeTrabajoArchivosPostgres(UnidadDeTrabajoPostgres):
    convocatorias: ConvocatoriasPostgres
    archivos: ArchivosPanelPostgres
    enlaces_web: EnlacesWebPostgres
    medios: MediosPagoPostgres

    def __enter__(self) -> Self:
        super().__enter__()
        self.convocatorias = ConvocatoriasPostgres(self.conexion)
        self.archivos = ArchivosPanelPostgres(self.conexion)
        self.enlaces_web = EnlacesWebPostgres(self.conexion)
        self.medios = MediosPagoPostgres(self.conexion)
        return self
