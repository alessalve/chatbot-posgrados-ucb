"""Modelos de lectura: los datos que los puertos devuelven, ya preparados para
responder. No tienen reglas; las reglas están en app/dominio/."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.dominio.academico import DatosModulo
from app.dominio.inscripcion import PasoProcedimiento, PerfilPostulante
from app.dominio.oferta import EstadoOferta


@dataclass(frozen=True)
class ConvocatoriaVigente:
    id: int
    programa: str
    numero_version: int
    estado_oferta: EstadoOferta


@dataclass(frozen=True)
class DatosConsulta:
    estado_oferta: EstadoOferta
    fecha_inicio: date | None
    planes_disponibles: list[str]
    # Campos del plan solicitado. Quedan en None si ningún plan coincide.
    plan: str | None
    pago_inicial: Decimal | None
    moneda: str | None
    pago_requerido: bool | None


@dataclass(frozen=True)
class PlanResumen:
    nombre: str
    pago_inicial: Decimal
    moneda: str


@dataclass(frozen=True)
class DatosInscripcion:
    estado_oferta: EstadoOferta
    perfiles: list[PerfilPostulante]
    pasos: list[PasoProcedimiento]
    planes: list[PlanResumen]
    formulario: str | None
    carrera: str | None
    director: str | None
    agenda: str | None


@dataclass(frozen=True)
class ModuloResumen:
    orden: int
    nombre: str
    tipo: str
    docentes: list[str]


@dataclass(frozen=True)
class PlanDetalle:
    nombre: str
    monto_total: Decimal
    pago_inicial: Decimal
    cantidad_cuotas: int
    monto_cuota: Decimal | None
    moneda: str
    pago_inicial_requerido: bool


@dataclass(frozen=True)
class CuentaBancaria:
    banco: str
    tipo_cuenta: str
    numero_cuenta: str
    titular: str
    nit: str | None
    permite_deposito: bool
    permite_transferencia: bool


@dataclass(frozen=True)
class Descuento:
    tipo: str
    perfil: str
    perfil_nombre: str
    porcentaje: Decimal
    es_grupal: bool
    minimo_personas: int | None
    condiciones: str | None


@dataclass(frozen=True)
class FichaConvocatoria:
    convocatoria_id: int
    programa: str
    numero_version: int
    estado_oferta: EstadoOferta
    resumen: str | None
    aprendizajes: str | None
    modalidad: str | None
    descripcion_modalidad: str | None
    fecha_inicio: date | None
    fecha_fin: date | None
    horario_general: str | None
    modulos: list[ModuloResumen]
    planes: list[PlanDetalle]
    cuentas: list[CuentaBancaria]
    publico_objetivo: str | None = None
    descuentos: list[Descuento] = field(default_factory=list)


@dataclass(frozen=True)
class Candidato:
    modulo: DatosModulo
    similitud: float
