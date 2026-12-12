"""Modelos de lectura: los datos que los puertos devuelven, ya preparados para
responder. No tienen reglas; las reglas están en app/dominio/."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.dominio.academico import DatosModulo
from app.dominio.contacto import Contacto
from app.dominio.inscripcion import PasoProcedimiento, PerfilPostulante, RequisitoDocumento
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
    pago_inicial: Decimal | None  # vacío: el plan publica solo el precio total
    moneda: str


@dataclass(frozen=True)
class ContactoInstitucional:
    nombre: str
    cargo: str | None
    correo: str | None
    telefono: str | None


@dataclass(frozen=True)
class Adjunto:
    """Un archivo que el chat envía junto con su respuesta (por ejemplo, la guía de
    titulación en PDF). La página de prueba lo muestra como documento y WhatsApp lo
    enviará como documento; url es la dirección desde donde se descarga."""

    titulo: str
    nombre_archivo: str
    tipo_mime: str
    tamano_bytes: int
    url: str


@dataclass(frozen=True)
class Material:
    """Un archivo informativo de una convocatoria (etapa 6): brochure, afiche o
    documento informativo. El chat lo envía cuando se lo piden."""

    tipo: str
    adjunto: Adjunto


@dataclass(frozen=True)
class DatosTitulacion:
    """La guía del trámite de titulación (archivo) y sus contactos exclusivos."""

    guia: Adjunto | None
    contactos: list[ContactoInstitucional] = field(default_factory=list)


@dataclass(frozen=True)
class DatosInscripcion:
    estado_oferta: EstadoOferta
    perfiles: list[PerfilPostulante]
    pasos: list[PasoProcedimiento]  # institucionales: valen para todos los programas
    pasos_titulacion: list[PasoProcedimiento]  # de la carrera del programa
    planes: list[PlanResumen]
    formulario: str | None
    carrera: str | None
    director: str | None
    responsable: str | None  # responsable académico de la carrera
    coordinador: str | None  # coordinador de consultas del departamento
    coordinador_telefono: str | None
    requisitos: list[RequisitoDocumento] = field(default_factory=list)
    normas: str | None = None  # enlace de las Normas Específicas de Postgrado
    contacto: Contacto | None = None  # a quién consultar lo que el chat no tiene
    # Plantillas de los requisitos (por ejemplo, un formulario para llenar): se adjuntan
    # al responder los requisitos (etapa 6).
    plantillas: tuple[Adjunto, ...] = ()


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
    # Pago inicial, cuotas y monto de cuota: los tres o ninguno (migración 24). Sin
    # ellos, el plan publica solo el precio total.
    pago_inicial: Decimal | None
    cantidad_cuotas: int | None
    monto_cuota: Decimal | None
    moneda: str
    pago_inicial_requerido: bool
    condiciones: str | None = None


@dataclass(frozen=True)
class CuentaBancaria:
    banco: str
    tipo_cuenta: str
    numero_cuenta: str
    titular: str
    nit: str | None


@dataclass(frozen=True)
class Descuento:
    """Un descuento tal como se publica (migración 24): nombre, porcentaje y una
    descripción literal (condiciones, mínimo de personas, si se suma al pago al contado).
    Sin perfil vale para todos: es el del pago al contado."""

    nombre: str
    perfil: str | None
    perfil_nombre: str | None
    porcentaje: Decimal
    descripcion: str | None = None

    @property
    def para_todos(self) -> bool:
        return self.perfil is None


@dataclass(frozen=True)
class FichaConvocatoria:
    convocatoria_id: int
    programa: str
    numero_version: int
    estado_oferta: EstadoOferta
    objetivo: str | None
    perfil_egreso: str | None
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
    duracion: str | None = None  # tal como se publica: «6 meses», «8 semestres»
    horas_academicas: int | None = None
    contacto: Contacto | None = None  # a quién consultar lo que el chat no tiene
    sede: str | None = None
    # Etapa 6: el brochure, el afiche y los documentos informativos vigentes, y la imagen
    # de cada QR de pago habilitado.
    materiales: list[Material] = field(default_factory=list)
    qrs: list[Adjunto] = field(default_factory=list)


@dataclass(frozen=True)
class Candidato:
    modulo: DatosModulo
    similitud: float
