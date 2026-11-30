"""Respuestas sobre una convocatoria armadas con datos estructurados, sin LLM.

Cada función recibe la ficha completa de la convocatoria y devuelve una Parte.
Son funciones puras: se prueban sin base de datos.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.consultas import (
    EstadoOferta,
    Parte,
    convocatoria_no_disponible,
    formatear_fecha,
    formatear_importe,
)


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


def titulo(ficha: FichaConvocatoria) -> str:
    return f"{ficha.programa} ({ficha.numero_version}.ª versión)"


def no_disponible(ficha: FichaConvocatoria, tema: str) -> Parte | None:
    return convocatoria_no_disponible(ficha.estado_oferta, tema)


def describir_fechas(ficha: FichaConvocatoria) -> Parte:
    if ficha.fecha_inicio is None:
        return Parte("informacion_insuficiente", "Las fechas de esta versión están por confirmar.")

    verbo = "inició" if ficha.estado_oferta == "en_curso" else "inicia"
    texto = f"El diplomado {verbo} el {formatear_fecha(ficha.fecha_inicio)}"
    if ficha.fecha_fin is not None:
        texto += f" y su conclusión está programada para el {formatear_fecha(ficha.fecha_fin)}"
    return Parte("respondida", f"{texto}.")


def describir_modalidad(ficha: FichaConvocatoria) -> Parte:
    if not ficha.modalidad:
        return Parte("informacion_insuficiente", "La modalidad de esta versión está por confirmar.")

    texto = f"La modalidad es {ficha.modalidad}."
    if ficha.descripcion_modalidad:
        texto += f" {ficha.descripcion_modalidad}"
    if ficha.horario_general:
        texto += f"\nHorario: {ficha.horario_general}"
    else:
        texto += "\nEl horario de las clases está por confirmar."
    return Parte("respondida", texto)


def describir_plan(plan: PlanDetalle) -> str:
    total = formatear_importe(plan.monto_total, plan.moneda)
    if plan.cantidad_cuotas == 0:
        return f"{plan.nombre}: un único pago de {total}."
    inicial = formatear_importe(plan.pago_inicial, plan.moneda)
    cuota = formatear_importe(plan.monto_cuota or Decimal(0), plan.moneda)
    return (
        f"{plan.nombre}: {total} en total, con un pago inicial de {inicial} "
        f"y {plan.cantidad_cuotas} cuotas de {cuota}."
    )


def describir_inversion(ficha: FichaConvocatoria) -> Parte:
    if not ficha.planes:
        return Parte("informacion_insuficiente", "La inversión de esta versión está por confirmar.")

    lineas = "\n".join(f"• {describir_plan(p)}" for p in ficha.planes)
    texto = f"La inversión tiene estos planes:\n{lineas}"
    if any(p.pago_inicial_requerido for p in ficha.planes):
        texto += "\nEl pago inicial del plan que elijas es un requisito para la inscripción."
    return Parte("respondida", texto)


def describir_cuenta(cuenta: CuentaBancaria) -> str:
    formas = [
        forma
        for forma, permitida in (
            ("depósito", cuenta.permite_deposito),
            ("transferencia", cuenta.permite_transferencia),
        )
        if permitida
    ]
    texto = (
        f"{' o '.join(formas).capitalize()} a la cuenta {cuenta.tipo_cuenta.lower()} "
        f"N.º {cuenta.numero_cuenta} del {cuenta.banco}, a nombre de {cuenta.titular}"
    )
    if cuenta.nit:
        texto += f" (NIT {cuenta.nit})"
    return f"{texto}."


def describir_medios_pago(ficha: FichaConvocatoria) -> Parte:
    if not ficha.cuentas:
        return Parte("informacion_insuficiente", "Las formas de pago están por confirmar.")

    lineas = "\n".join(f"• {describir_cuenta(c)}" for c in ficha.cuentas)
    return Parte("respondida", f"Puedes pagar de estas formas:\n{lineas}")


def describir_docentes(ficha: FichaConvocatoria) -> Parte:
    con_docentes = [m for m in ficha.modulos if m.docentes]
    if not con_docentes:
        return Parte("informacion_insuficiente", "El plantel docente de esta versión está por confirmar.")

    lineas = "\n".join(f"{m.orden}. {m.nombre}: {', '.join(m.docentes)}" for m in con_docentes)
    return Parte("respondida", f"Estos son los docentes de cada módulo:\n{lineas}")


def lista_modulos(ficha: FichaConvocatoria) -> str:
    return "\n".join(f"{m.orden}. {m.nombre}" for m in ficha.modulos)


def describir_malla(ficha: FichaConvocatoria) -> Parte:
    if not ficha.modulos:
        return Parte("informacion_insuficiente", "La malla de esta versión está por confirmar.")

    texto = ""
    if ficha.aprendizajes:
        texto = f"Aprenderás sobre: {ficha.aprendizajes}\n\n"
    texto += f"La malla tiene estos módulos:\n{lista_modulos(ficha)}"
    return Parte("respondida", texto)


def describir_general(ficha: FichaConvocatoria) -> Parte:
    bloques = [f"Te cuento sobre el {titulo(ficha)}."]
    if ficha.resumen:
        bloques[0] += f" {ficha.resumen}"

    if ficha.modalidad:
        modalidad = f"Modalidad: {ficha.modalidad}."
        if ficha.descripcion_modalidad:
            modalidad += f" {ficha.descripcion_modalidad}"
        bloques.append(modalidad)

    fechas = describir_fechas(ficha)
    if fechas.estado == "respondida":
        bloques.append(fechas.texto)

    if ficha.modulos:
        bloques.append(f"Módulos:\n{lista_modulos(ficha)}")

    if ficha.planes:
        bloques.append("Inversión:\n" + "\n".join(f"• {describir_plan(p)}" for p in ficha.planes))

    bloques.append(
        "También puedo contarte sobre los docentes, las formas de pago, los pasos para "
        "inscribirte o lo que verás en cada módulo."
    )
    return Parte("respondida", "\n\n".join(bloques))
