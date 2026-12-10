"""Convocatorias vigentes y su ficha: implementa CatalogoOferta y CatalogoConsultas."""

from psycopg.rows import class_row

from app.adaptadores.salida.postgres.conexion import Conectar
from app.aplicacion.modelos import (
    ConvocatoriaVigente,
    CuentaBancaria,
    DatosConsulta,
    Descuento,
    FichaConvocatoria,
    ModuloResumen,
    PlanDetalle,
)
from app.dominio.contacto import Contacto, elegir_contacto
from app.dominio.oferta import ESTADOS_VIGENTES


class OfertaPostgres:
    def __init__(self, conectar: Conectar):
        self.conectar = conectar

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
                       c.publico_objetivo, c.duracion, c.horas_academicas, p.sede,
                       ca.nombre, ca.responsable_academico_nombre,
                       ca.responsable_academico_telefono, d.coordinador_nombre,
                       d.coordinador_telefono
                FROM convocatorias c
                JOIN programas p ON p.id = c.programa_id
                JOIN departamentos d ON d.id = p.departamento_id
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
                    SELECT m.orden, m.nombre, m.tipo,
                           coalesce(
                               array_agg(d.nombre_completo ORDER BY d.nombre_completo)
                                   FILTER (WHERE d.id IS NOT NULL),
                               '{}'
                           ) AS docentes
                    FROM contenidos_academicos m
                    LEFT JOIN contenidos_docentes md ON md.contenido_id = m.id
                    LEFT JOIN docentes d ON d.id = md.docente_id
                    WHERE m.convocatoria_id = %s
                    GROUP BY m.id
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
                    ORDER BY id
                    """,
                    (convocatoria_id,),
                ).fetchall()

            # Cuentas de la convocatoria primero y luego las institucionales.
            with conexion.cursor(row_factory=class_row(CuentaBancaria)) as cursor:
                cuentas = cursor.execute(
                    """
                    SELECT banco, tipo_cuenta, numero_cuenta, titular, nit,
                           permite_deposito, permite_transferencia
                    FROM medios_pago
                    WHERE tipo = 'cuenta_bancaria'
                      AND habilitado
                      AND (convocatoria_id = %s OR convocatoria_id IS NULL)
                      AND (vigente_desde IS NULL OR vigente_desde <= current_date)
                      AND (vigente_hasta IS NULL OR vigente_hasta >= current_date)
                    ORDER BY convocatoria_id IS NULL, id
                    """,
                    (convocatoria_id,),
                ).fetchall()

            # Descuentos que alcanzan a esta convocatoria: los propios, los de su tipo
            # de programa y los generales. Si hay varios del mismo tipo para un perfil,
            # gana el más específico (el primero en este orden). El del pago al contado
            # va primero: vale para todos los perfiles.
            with conexion.cursor(row_factory=class_row(Descuento)) as cursor:
                encontrados = cursor.execute(
                    """
                    SELECT d.tipo_descuento AS tipo, d.perfil, pp.nombre AS perfil_nombre,
                           d.porcentaje, d.es_grupal, d.minimo_personas, d.condiciones,
                           d.acumulable_con_contado, d.por_pago_al_contado
                    FROM descuentos d
                    LEFT JOIN perfiles_postulante pp ON pp.codigo = d.perfil
                    JOIN convocatorias c ON c.id = %s
                    JOIN programas p ON p.id = c.programa_id
                    WHERE d.vigente
                      AND (d.convocatoria_id = c.id
                           OR (d.convocatoria_id IS NULL
                               AND (d.tipo_programa IS NULL OR d.tipo_programa = p.tipo)))
                    ORDER BY NOT d.por_pago_al_contado, pp.orden NULLS FIRST, d.convocatoria_id IS NULL, d.tipo_programa IS NULL, d.id
                    """,
                    (convocatoria_id,),
                ).fetchall()
        descuentos, vistos = [], set()
        for descuento in encontrados:
            if (descuento.perfil, descuento.tipo) not in vistos:
                vistos.add((descuento.perfil, descuento.tipo))
                descuentos.append(descuento)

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
        )

    def contacto_general(self) -> Contacto | None:
        """El coordinador de consultas del (primer) departamento que lo tiene registrado."""
        with self.conectar() as conexion:
            fila = conexion.execute(
                """
                SELECT coordinador_nombre, coordinador_telefono
                FROM departamentos
                WHERE coordinador_nombre IS NOT NULL
                ORDER BY id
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
                               ORDER BY todos.id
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
