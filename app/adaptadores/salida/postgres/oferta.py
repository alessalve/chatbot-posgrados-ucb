"""Convocatorias vigentes y su ficha: implementa CatalogoOferta y CatalogoConsultas."""

from psycopg.rows import class_row

from app.adaptadores.salida.postgres.conexion import Conectar
from app.aplicacion.modelos import (
    Adjunto,
    ConvocatoriaVigente,
    CuentaBancaria,
    DatosConsulta,
    Descuento,
    FichaConvocatoria,
    Material,
    ModuloResumen,
    PlanDetalle,
)
from app.dominio.contacto import Contacto, elegir_contacto
from app.dominio.oferta import ESTADOS_VIGENTES


# El orden en que el chat envía el material de una convocatoria.
ORDEN_MATERIALES = ["brochure", "afiche", "documento_informativo"]


class OfertaPostgres:
    def __init__(self, conectar: Conectar, url_archivos: str = "/archivos"):
        self.conectar = conectar
        # Prefijo de los enlaces a los archivos que sirve la API (ver http/archivos.py).
        self.url_archivos = url_archivos.rstrip("/")

    def _adjunto(self, archivo_id: int, titulo: str, nombre: str, tipo_mime: str, tamano: int) -> Adjunto:
        return Adjunto(titulo, nombre, tipo_mime, tamano, f"{self.url_archivos}/{archivo_id}")

    def listar_vigentes(self) -> list[ConvocatoriaVigente]:
        with self.conectar() as conexion:
            with conexion.cursor(row_factory=class_row(ConvocatoriaVigente)) as cursor:
                return cursor.execute(
                    """
                    SELECT c.id, p.nombre AS programa, c.numero_version, c.estado_oferta
                    FROM convocatorias c
                    JOIN programas p ON p.id = c.programa_id
                    WHERE c.estado_oferta = ANY(%s)
                    ORDER BY array_position(%s, c.estado_oferta), p.nombre, c.numero_version DESC
                    """,
                    # Primero las de inscripciones abiertas, después el resto.
                    (list(ESTADOS_VIGENTES), ["inscripciones_abiertas", *ESTADOS_VIGENTES]),
                ).fetchall()

    def buscar_ficha(self, convocatoria_id: int) -> FichaConvocatoria | None:
        with self.conectar() as conexion:
            fila = conexion.execute(
                """
                SELECT c.id, p.nombre, c.numero_version, c.estado_oferta, c.objetivo,
                       c.perfil_egreso, c.modalidad, c.descripcion_modalidad,
                       c.fecha_inicio_programada, c.fecha_fin_programada, c.horario_general,
                       c.publico_objetivo, c.duracion, c.horas_academicas, c.sede,
                       ca.nombre, k.responsable_nombre, k.responsable_telefono,
                       k.coordinador_nombre, k.coordinador_telefono
                FROM convocatorias c
                JOIN programas p ON p.id = c.programa_id
                JOIN contactos_academicos k ON k.programa_id = p.id  -- migración 23
                LEFT JOIN carreras ca ON ca.id = p.carrera_id
                WHERE c.id = %s
                """,
                (convocatoria_id,),
            ).fetchone()
            if fila is None:
                return None

            with conexion.cursor(row_factory=class_row(ModuloResumen)) as cursor:
                modulos = cursor.execute(
                    """
                    SELECT m.orden, m.nombre, t.codigo AS tipo,
                           coalesce(
                               array_agg(d.nombre_completo ORDER BY d.nombre_completo)
                                   FILTER (WHERE d.id IS NOT NULL),
                               '{}'
                           ) AS docentes
                    FROM contenidos_academicos m
                    JOIN tipos_contenido_academico t ON t.id = m.tipo_contenido_id
                    LEFT JOIN contenidos_docentes md ON md.contenido_id = m.id
                    LEFT JOIN docentes d ON d.id = md.docente_id
                    WHERE m.convocatoria_id = %s
                    GROUP BY m.id, t.codigo
                    ORDER BY m.orden
                    """,
                    (convocatoria_id,),
                ).fetchall()

            # El plan de pago de la versión, tal como se publica. Los descuentos (también
            # el del pago al contado) se informan aparte, sin calcular montos (migración 20).
            with conexion.cursor(row_factory=class_row(PlanDetalle)) as cursor:
                planes = cursor.execute(
                    """
                    SELECT nombre, monto_total, pago_inicial, cantidad_cuotas, monto_cuota,
                           moneda,
                           requiere_pago_inicial_para_inscripcion AS pago_inicial_requerido,
                           condiciones
                    FROM planes_pago
                    WHERE convocatoria_id = %s
                    """,
                    (convocatoria_id,),
                ).fetchall()

            # Cuentas de la convocatoria primero y luego las institucionales.
            with conexion.cursor(row_factory=class_row(CuentaBancaria)) as cursor:
                cuentas = cursor.execute(
                    """
                    SELECT banco, tipo_cuenta, numero_cuenta, titular, nit
                    FROM medios_pago
                    WHERE tipo = 'cuenta_bancaria' AND habilitado
                    ORDER BY id
                    """
                ).fetchall()

            # Etapa 6: el material informativo vigente de la convocatoria y el QR de cada
            # medio de pago habilitado (la ruta /archivos los entrega con la misma regla).
            materiales = [
                Material(tipo, self._adjunto(*resto)) for tipo, *resto in conexion.execute(
                    """
                    SELECT tipo, id, titulo, nombre_archivo, tipo_mime, tamano_bytes
                    FROM archivos
                    WHERE convocatoria_id = %s AND vigente AND tipo = ANY(%s)
                    ORDER BY array_position(%s, tipo), subido_en, id
                    """,
                    (convocatoria_id, ORDEN_MATERIALES, ORDEN_MATERIALES),
                ).fetchall()
            ]
            qrs = [
                self._adjunto(*fila) for fila in conexion.execute(
                    """
                    SELECT a.id, a.titulo, a.nombre_archivo, a.tipo_mime, a.tamano_bytes
                    FROM medios_pago m
                    JOIN archivos a ON a.id = m.archivo_id
                    WHERE m.tipo = 'qr' AND m.habilitado AND a.vigente
                    ORDER BY m.id
                    """
                ).fetchall()
            ]

            # Los descuentos valen para todos los programas (migración 24). El del pago
            # al contado (sin perfil) va primero: vale para todos los perfiles.
            with conexion.cursor(row_factory=class_row(Descuento)) as cursor:
                descuentos = cursor.execute(
                    """
                    SELECT d.nombre, pp.codigo AS perfil, pp.nombre AS perfil_nombre,
                           d.porcentaje, d.descripcion
                    FROM descuentos d
                    LEFT JOIN perfiles_postulante pp ON pp.id = d.perfil_id
                    WHERE d.perfil_id IS NULL OR pp.activo
                    ORDER BY pp.orden NULLS FIRST, d.id
                    """
                ).fetchall()

        (id_, programa, version, estado, objetivo, perfil_egreso, modalidad,
         descripcion_modalidad, inicio, fin, horario, publico_objetivo, duracion, horas, sede,
         *personas) = fila
        return FichaConvocatoria(
            convocatoria_id=id_,
            programa=programa,
            numero_version=version,
            estado_oferta=estado,
            objetivo=objetivo,
            perfil_egreso=perfil_egreso,
            modalidad=modalidad,
            descripcion_modalidad=descripcion_modalidad,
            fecha_inicio=inicio,
            fecha_fin=fin,
            horario_general=horario,
            modulos=modulos,
            planes=planes,
            cuentas=cuentas,
            publico_objetivo=publico_objetivo,
            descuentos=descuentos,
            duracion=duracion,
            horas_academicas=horas,
            contacto=elegir_contacto(*personas),
            sede=sede,
            materiales=materiales,
            qrs=qrs,
        )

    def contacto_general(self) -> Contacto | None:
        """El coordinador de consultas del (primer) departamento que lo tiene registrado."""
        with self.conectar() as conexion:
            fila = conexion.execute(
                """
                SELECT u.nombre, u.telefono_publico
                FROM departamentos d
                JOIN usuarios u ON u.id = d.coordinador_id AND u.activo  -- migración 23
                ORDER BY d.id
                LIMIT 1
                """
            ).fetchone()
        return None if fila is None else elegir_contacto(None, None, None, *fila)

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
