"""Respuestas sobre una convocatoria armadas con datos estructurados, sin LLM.

Cada función recibe la ficha completa de la convocatoria y devuelve una Parte.
Son funciones puras: se prueban sin base de datos.
"""

from decimal import Decimal

from app.aplicacion.formato import formatear_fecha, formatear_importe, formatear_porcentaje
from app.aplicacion.modelos import (
    ConvocatoriaVigente,
    CuentaBancaria,
    Descuento,
    FichaConvocatoria,
    ModuloResumen,
    PlanDetalle,
)
from app.aplicacion.respuestas import Parte, convocatoria_no_disponible
from app.dominio.inscripcion import PerfilPostulante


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


def describir_docentes_nombrados(ficha: FichaConvocatoria, nombres: list[str]) -> Parte:
    """Respuesta cuando el mensaje nombra a uno o más docentes: qué dicta cada uno."""
    lineas = []
    for nombre in nombres:
        modulos = [m for m in ficha.modulos if nombre in m.docentes]
        lineas.append(f"{nombre} dicta {unir_titulos(modulos)}.")
    return Parte("respondida", "\n".join(lineas))


def unir_titulos(modulos: list[ModuloResumen]) -> str:
    titulos = [
        f"el «{m.nombre}»" if m.tipo == "trabajo_final" else f"el módulo {m.orden}, «{m.nombre}»"
        for m in modulos
    ]
    return titulos[0] if len(titulos) == 1 else f"{', '.join(titulos[:-1])} y {titulos[-1]}"


def describir_publico(ficha: FichaConvocatoria, perfiles: list[PerfilPostulante]) -> Parte:
    """A quién está dirigido el programa y con qué perfiles puede inscribirse una persona."""
    bloques = []
    if ficha.publico_objetivo:
        bloques.append(f"Público al que está dirigido: {ficha.publico_objetivo}")
    if perfiles:
        lineas = "\n".join(
            f"• {p.nombre}" + (f": {p.descripcion}" if p.descripcion else "") for p in perfiles
        )
        bloques.append(
            f"Puedes inscribirte con uno de estos perfiles:\n{lineas}\n\n"
            "Si me dices cuál es tu caso, te indico los pasos de inscripción."
        )
    if not bloques:
        return Parte("informacion_insuficiente", "El público objetivo de esta versión está por confirmar.")
    return Parte("respondida", "\n\n".join(bloques))


def describir_programas(vigentes: list[ConvocatoriaVigente]) -> Parte:
    if not vigentes:
        return Parte("informacion_insuficiente", "En este momento no hay programas con inscripciones abiertas.")
    if len(vigentes) == 1:
        v = vigentes[0]
        return Parte(
            "respondida",
            f"Actualmente tenemos abierta la inscripción del {v.programa} ({v.numero_version}.ª versión).",
        )
    lineas = "\n".join(f"{i}. {v.programa} ({v.numero_version}.ª versión)" for i, v in enumerate(vigentes, 1))
    return Parte("respondida", f"Estos son los programas con inscripciones abiertas:\n{lineas}")


DESCUENTOS_POR_CONFIRMAR = "Las condiciones de descuento para esta versión están por confirmar."
# Decisión del 30/11/2026: se informa el porcentaje; el monto final no se calcula.
AVISO_MONTO = "El coordinador te confirma el monto final al inscribirte."


def describir_descuento(descuento: Descuento, con_perfil: bool) -> str:
    texto = f"{descuento.tipo}: {formatear_porcentaje(descuento.porcentaje)} de descuento"
    if con_perfil:
        texto = f"{descuento.perfil_nombre}, {texto[0].lower()}{texto[1:]}"
    if descuento.es_grupal:
        texto += f", para grupos de al menos {descuento.minimo_personas} personas"
    texto += "."
    if descuento.condiciones:
        texto += f" {descuento.condiciones.strip()}"
    return f"• {texto}"


def describir_descuentos(ficha: FichaConvocatoria, perfil: str | None) -> Parte:
    """Descuentos del perfil de la persona si se conoce; si no, todos los vigentes."""
    if not ficha.descuentos:
        return Parte("informacion_insuficiente", DESCUENTOS_POR_CONFIRMAR)

    propios = [d for d in ficha.descuentos if d.perfil == perfil]
    if propios:
        lineas = "\n".join(describir_descuento(d, con_perfil=False) for d in propios)
        texto = f"Con el perfil «{propios[0].perfil_nombre}» tienes estos descuentos:\n{lineas}"
    else:
        lineas = "\n".join(describir_descuento(d, con_perfil=True) for d in ficha.descuentos)
        texto = f"Estos son los descuentos vigentes según tu perfil:\n{lineas}"
        if perfil is not None:
            texto = f"No hay descuentos registrados para tu perfil. {texto}"
    return Parte("respondida", f"{texto}\n{AVISO_MONTO}")
