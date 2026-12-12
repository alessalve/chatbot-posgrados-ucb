"""Repositorios de pagos para el panel: plan de pago de cada convocatoria, medios de
pago institucionales y descuentos. SQL explícito con parámetros (%s), dentro de la
transacción de la unidad de trabajo.

Las reglas de la base siguen como última barrera: planes_pago_total_cuadra,
planes_pago_cuotas_completas, medios_pago_datos_por_tipo, porcentaje en rango y
nombre de descuento único.
"""

from typing import Self

import psycopg

from app.adaptadores.salida.postgres.convocatorias import ConvocatoriasPostgres
from app.adaptadores.salida.postgres.unidad_de_trabajo import UnidadDeTrabajoPostgres
from app.aplicacion.panel.puertos import DescuentoGuardado, MedioDePago, Perfil
from app.dominio.pagos import CuentaBancaria, Descuento, PlanDePago

COLUMNAS_PLAN = ("nombre", "moneda", "monto_total", "pago_inicial", "cantidad_cuotas", "monto_cuota",
                 "requiere_pago_inicial_para_inscripcion", "condiciones")


class PlanesPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    def buscar(self, convocatoria_id: int) -> PlanDePago | None:
        fila = self.conexion.execute(
            f"SELECT {', '.join(COLUMNAS_PLAN)} FROM planes_pago WHERE convocatoria_id = %s", (convocatoria_id,)
        ).fetchone()
        if fila is None:
            return None
        nombre, moneda, total, inicial, cuotas, cuota, requiere, condiciones = fila
        return PlanDePago(total, nombre, moneda, inicial, cuotas, cuota, requiere, condiciones)

    def guardar(self, convocatoria_id: int, plan: PlanDePago) -> None:
        valores = (plan.nombre, plan.moneda, plan.monto_total, plan.pago_inicial, plan.cantidad_cuotas,
                   plan.monto_cuota, plan.requiere_pago_inicial, plan.condiciones)
        self.conexion.execute(
            f"INSERT INTO planes_pago (convocatoria_id, {', '.join(COLUMNAS_PLAN)}) "
            f"VALUES (%s, {', '.join(['%s'] * len(COLUMNAS_PLAN))}) "
            f"ON CONFLICT (convocatoria_id) DO UPDATE SET "
            f"{', '.join(f'{c} = EXCLUDED.{c}' for c in COLUMNAS_PLAN)}",
            (convocatoria_id, *valores),
        )

    def eliminar(self, convocatoria_id: int) -> None:
        self.conexion.execute("DELETE FROM planes_pago WHERE convocatoria_id = %s", (convocatoria_id,))


class MediosPagoPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    CONSULTA = ("SELECT id, tipo, banco, tipo_cuenta, numero_cuenta, titular, nit, habilitado, archivo_id "
                "FROM medios_pago {condicion} ORDER BY id")

    @staticmethod
    def _medio(fila) -> MedioDePago:
        id_, tipo, banco, tipo_cuenta, numero, titular, nit, habilitado, archivo_id = fila
        cuenta = CuentaBancaria(banco, tipo_cuenta, numero, titular, nit) if tipo == "cuenta_bancaria" else None
        return MedioDePago(id_, tipo, cuenta, habilitado, archivo_id)

    def listar(self) -> list[MedioDePago]:
        return [self._medio(f) for f in self.conexion.execute(self.CONSULTA.format(condicion="")).fetchall()]

    def buscar(self, medio_id: int) -> MedioDePago | None:
        fila = self.conexion.execute(self.CONSULTA.format(condicion="WHERE id = %s"), (medio_id,)).fetchone()
        return self._medio(fila) if fila else None

    def crear_cuenta(self, cuenta: CuentaBancaria) -> int:
        return self.conexion.execute(
            "INSERT INTO medios_pago (tipo, banco, tipo_cuenta, numero_cuenta, titular, nit) "
            "VALUES ('cuenta_bancaria', %s, %s, %s, %s, %s) RETURNING id",
            (cuenta.banco, cuenta.tipo_cuenta, cuenta.numero_cuenta, cuenta.titular, cuenta.nit),
        ).fetchone()[0]

    def crear_qr(self, archivo_id: int) -> int:
        return self.conexion.execute(
            "INSERT INTO medios_pago (tipo, archivo_id) VALUES ('qr', %s) RETURNING id", (archivo_id,)).fetchone()[0]

    def actualizar_cuenta(self, medio_id: int, cuenta: CuentaBancaria) -> None:
        self.conexion.execute(
            "UPDATE medios_pago SET banco = %s, tipo_cuenta = %s, numero_cuenta = %s, titular = %s, nit = %s "
            "WHERE id = %s AND tipo = 'cuenta_bancaria'",
            (cuenta.banco, cuenta.tipo_cuenta, cuenta.numero_cuenta, cuenta.titular, cuenta.nit, medio_id),
        )

    def habilitar(self, medio_id: int, habilitado: bool) -> None:
        self.conexion.execute("UPDATE medios_pago SET habilitado = %s WHERE id = %s", (habilitado, medio_id))

    def eliminar(self, medio_id: int) -> None:
        self.conexion.execute("DELETE FROM medios_pago WHERE id = %s", (medio_id,))


class DescuentosPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    # Mismo orden que el chat: primero los que valen para todos, luego por perfil.
    CONSULTA = """
        SELECT d.id, d.nombre, d.porcentaje, d.perfil_id, d.descripcion, p.nombre, coalesce(p.activo, true)
        FROM descuentos d
        LEFT JOIN perfiles_postulante p ON p.id = d.perfil_id
        {condicion}
        ORDER BY p.orden NULLS FIRST, d.id
    """

    @staticmethod
    def _descuento(fila) -> DescuentoGuardado:
        id_, nombre, porcentaje, perfil_id, descripcion, perfil, activo = fila
        return DescuentoGuardado(id_, Descuento(nombre, porcentaje, perfil_id, descripcion), perfil, activo)

    def listar(self) -> list[DescuentoGuardado]:
        return [self._descuento(f) for f in self.conexion.execute(self.CONSULTA.format(condicion="")).fetchall()]

    def buscar(self, descuento_id: int) -> DescuentoGuardado | None:
        fila = self.conexion.execute(self.CONSULTA.format(condicion="WHERE d.id = %s"), (descuento_id,)).fetchone()
        return self._descuento(fila) if fila else None

    def existe_nombre(self, nombre: str, salvo_id: int | None = None) -> bool:
        return self.conexion.execute(
            "SELECT EXISTS (SELECT 1 FROM descuentos WHERE lower(btrim(nombre)) = lower(%s) "
            "AND id IS DISTINCT FROM %s)", (nombre, salvo_id)).fetchone()[0]

    def perfiles(self) -> list[Perfil]:
        return [Perfil(*f) for f in self.conexion.execute(
            "SELECT id, nombre, activo FROM perfiles_postulante ORDER BY orden").fetchall()]

    def crear(self, descuento: Descuento) -> int:
        return self.conexion.execute(
            "INSERT INTO descuentos (nombre, porcentaje, perfil_id, descripcion) VALUES (%s, %s, %s, %s) RETURNING id",
            (descuento.nombre, descuento.porcentaje, descuento.perfil_id, descuento.descripcion)).fetchone()[0]

    def actualizar(self, descuento_id: int, descuento: Descuento) -> None:
        self.conexion.execute(
            "UPDATE descuentos SET nombre = %s, porcentaje = %s, perfil_id = %s, descripcion = %s WHERE id = %s",
            (descuento.nombre, descuento.porcentaje, descuento.perfil_id, descuento.descripcion, descuento_id))

    def eliminar(self, descuento_id: int) -> None:
        self.conexion.execute("DELETE FROM descuentos WHERE id = %s", (descuento_id,))


class UnidadDeTrabajoPagosPostgres(UnidadDeTrabajoPostgres):
    convocatorias: ConvocatoriasPostgres
    planes: PlanesPostgres
    medios: MediosPagoPostgres
    descuentos: DescuentosPostgres

    def __enter__(self) -> Self:
        super().__enter__()
        self.convocatorias = ConvocatoriasPostgres(self.conexion)
        self.planes = PlanesPostgres(self.conexion)
        self.medios = MediosPagoPostgres(self.conexion)
        self.descuentos = DescuentosPostgres(self.conexion)
        return self
