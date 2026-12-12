"""Respuestas sobre una convocatoria armadas con datos estructurados, sin LLM.

Cada función recibe la ficha completa de la convocatoria y devuelve una Parte.
Son funciones puras: se prueban sin base de datos.
"""

from app.aplicacion.consultas.contacto import sin_informacion
from app.aplicacion.formato import (
    formatear_fecha,
    formatear_importe,
    formatear_porcentaje,
    unir_opciones,
)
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
from app.dominio.oferta import ETIQUETAS_ESTADO, informacion_completa


def titulo(ficha: FichaConvocatoria) -> str:
    return f"{ficha.programa} ({ficha.numero_version}.ª versión)"


def no_disponible(ficha: FichaConvocatoria, tema: str) -> Parte | None:
    return convocatoria_no_disponible(ficha.estado_oferta, tema)


def describir_fechas(ficha: FichaConvocatoria) -> Parte:
    if ficha.fecha_inicio is None:
        return sin_informacion(ficha.contacto)

    # Prefijo general (decisión del 09/12/2026): «el programa» sirve para un diplomado,
    # una maestría, un doctorado o una especialidad.
    verbo = "inició" if ficha.estado_oferta == "en_curso" else "inicia"
    texto = f"El programa {verbo} el {formatear_fecha(ficha.fecha_inicio)}"
    if ficha.fecha_fin is not None:
        texto += f" y su conclusión está programada para el {formatear_fecha(ficha.fecha_fin)}"
    return Parte("respondida", f"{texto}.")


def describir_duracion(ficha: FichaConvocatoria) -> str | None:
    """«Dura 6 meses (880 horas académicas).», «Dura 8 semestres.» Sin datos, None.
    La duración se guarda tal como se publica (migración 19)."""
    if ficha.duracion is None and ficha.horas_academicas is None:
        return None
    horas = f"{ficha.horas_academicas} horas académicas" if ficha.horas_academicas else None
    if ficha.duracion is None:
        return f"Tiene {horas}."
    return f"Dura {ficha.duracion} ({horas})." if horas else f"Dura {ficha.duracion}."


def describir_duracion_tema(ficha: FichaConvocatoria) -> Parte:
    """«¿Cuánto dura?»: se responde con la duración registrada, haya o no fecha de
    inicio (decisión del 09/12/2026)."""
    texto = describir_duracion(ficha)
    if texto is None:
        return sin_informacion(ficha.contacto)
    return Parte("respondida", texto)


def describir_objetivo(ficha: FichaConvocatoria) -> Parte:
    if not ficha.objetivo:
        return sin_informacion(ficha.contacto)
    return Parte("respondida", f"Objetivo del programa {titulo(ficha)}:\n{ficha.objetivo}")


def describir_perfil_egreso(ficha: FichaConvocatoria) -> Parte:
    if not ficha.perfil_egreso:
        return sin_informacion(ficha.contacto)
    return Parte("respondida", f"Perfil de egreso:\n{ficha.perfil_egreso}")


def objetivo_general(ficha: FichaConvocatoria) -> str | None:
    """El primer párrafo del objetivo: el objetivo general, sin los específicos."""
    if not ficha.objetivo:
        return None
    return ficha.objetivo.split("\n\n", 1)[0]


def describir_modalidad(ficha: FichaConvocatoria) -> Parte:
    if not ficha.modalidad:
        return sin_informacion(ficha.contacto)

    texto = f"La modalidad es {ficha.modalidad}."
    if ficha.descripcion_modalidad:
        texto += f" {ficha.descripcion_modalidad}"
    if ficha.horario_general:
        texto += f"\nHorario: {ficha.horario_general}"
    return Parte("respondida", texto)


def describir_horario(ficha: FichaConvocatoria) -> Parte:
    """«¿En qué horario son las clases?»: el horario tal como está en el brochure. Sin
    horario registrado, la modalidad (lo pertinente que sí hay)."""
    if not ficha.horario_general:
        return describir_modalidad(ficha)
    return Parte("respondida", f"Horario: {ficha.horario_general}")


def describir_plan(plan: PlanDetalle) -> str:
    total = formatear_importe(plan.monto_total, plan.moneda)
    if plan.pago_inicial is None or plan.cantidad_cuotas is None or plan.monto_cuota is None:
        return f"{plan.nombre}: {total} en total."  # el programa publica solo el precio total
    inicial = formatear_importe(plan.pago_inicial, plan.moneda)
    cuota = formatear_importe(plan.monto_cuota, plan.moneda)
    return (
        f"{plan.nombre}: {total} en total, con un pago inicial de {inicial} "
        f"y {plan.cantidad_cuotas} cuotas de {cuota}."
    )


def lineas_inversion(ficha: FichaConvocatoria) -> list[str]:
    """Los planes como se publican y, si lo hay, el descuento por pago al contado con su
    porcentaje: el monto con el descuento no se calcula (decisión del 09/12/2026)."""
    return [f"• {describir_plan(p)}" for p in ficha.planes] + [
        describir_descuento_contado(d) for d in ficha.descuentos if d.para_todos
    ]


def describir_inversion(ficha: FichaConvocatoria) -> Parte:
    if not ficha.planes:
        return sin_informacion(ficha.contacto)

    lineas = "\n".join(lineas_inversion(ficha))
    texto = f"La inversión tiene estos planes:\n{lineas}"
    if any(p.pago_inicial_requerido for p in ficha.planes):
        texto += "\nEl pago inicial del plan que elijas es un requisito para la inscripción."
    return Parte("respondida", texto)


def describir_cuenta(cuenta: CuentaBancaria) -> str:
    # Toda cuenta institucional admite depósito y transferencia (migración 24).
    texto = (
        f"Depósito o transferencia a la cuenta {cuenta.tipo_cuenta.lower()} "
        f"N.º {cuenta.numero_cuenta} del {cuenta.banco}, a nombre de {cuenta.titular}"
    )
    if cuenta.nit:
        texto += f" (NIT {cuenta.nit})"
    return f"{texto}."


def describir_medios_pago(ficha: FichaConvocatoria) -> Parte:
    """Las cuentas habilitadas y, si hay, el QR de pago: la imagen va adjunta (etapa 6)."""
    if not ficha.cuentas and not ficha.qrs:
        return sin_informacion(ficha.contacto)

    lineas = [f"• {describir_cuenta(c)}" for c in ficha.cuentas]
    lineas += [f"• Código QR «{qr.titulo}»: te envío la imagen para que la escanees desde la "
               "aplicación de tu banco." for qr in ficha.qrs]
    return Parte("respondida", "Puedes pagar de estas formas:\n" + "\n".join(lineas), adjuntos=tuple(ficha.qrs))


# Cómo se nombra cada material al enviarlo.
NOMBRES_MATERIAL = {"brochure": "el brochure", "afiche": "el afiche"}


def describir_materiales(ficha: FichaConvocatoria) -> Parte:
    """«¿Me pasas el brochure?»: el material informativo vigente, como archivos adjuntos."""
    if not ficha.materiales:
        return sin_informacion(ficha.contacto)
    nombres = [NOMBRES_MATERIAL.get(m.tipo, f"el documento «{m.adjunto.titulo}»") for m in ficha.materiales]
    return Parte("respondida", f"Te envío {unir_opciones(nombres)} del programa {titulo(ficha)}.",
                 adjuntos=tuple(m.adjunto for m in ficha.materiales))


def describir_docentes(ficha: FichaConvocatoria) -> Parte:
    con_docentes = [m for m in ficha.modulos if m.docentes]
    if not con_docentes:
        return sin_informacion(ficha.contacto)

    lineas = "\n".join(f"{m.orden}. {m.nombre}: {', '.join(m.docentes)}" for m in con_docentes)
    return Parte("respondida", f"Estos son los docentes del programa:\n{lineas}")


def lista_modulos(ficha: FichaConvocatoria) -> str:
    return "\n".join(f"{m.orden}. {m.nombre}" for m in ficha.modulos)


def describir_malla(ficha: FichaConvocatoria) -> Parte:
    if not ficha.modulos:
        return sin_informacion(ficha.contacto)

    return Parte("respondida", f"Este es el contenido académico del programa:\n{lista_modulos(ficha)}")


def describir_basico(ficha: FichaConvocatoria) -> Parte:
    """Información de un programa que no tiene las inscripciones abiertas: su estado y
    su objetivo (decisión del 08/12/2026)."""
    estado = ETIQUETAS_ESTADO.get(ficha.estado_oferta, ficha.estado_oferta.replace("_", " "))
    bloques = [f"Te cuento sobre el programa {titulo(ficha)}. Estado: {estado}."]
    general = objetivo_general(ficha)
    if general:
        bloques.append(f"Objetivo: {general}")
    bloques.append(SOLO_BASICO)
    return Parte("respondida", "\n\n".join(bloques))


SOLO_BASICO = (
    "De este programa puedo contarte su objetivo, el perfil de egreso y el contenido académico. "
    "Si quieres, te aviso cuando se abran las inscripciones de la próxima versión."
)


def tema_no_disponible(ficha: FichaConvocatoria) -> Parte:
    """Pregunta por la inscripción, el precio o las fechas de un programa que no tiene
    las inscripciones abiertas."""
    estado = ETIQUETAS_ESTADO.get(ficha.estado_oferta, ficha.estado_oferta.replace("_", " "))
    return Parte(
        "convocatoria_no_disponible",
        f"El programa {titulo(ficha)} no tiene las inscripciones abiertas (estado: {estado}). {SOLO_BASICO}",
    )


def describir_general(ficha: FichaConvocatoria) -> Parte:
    if not informacion_completa(ficha.estado_oferta):
        return describir_basico(ficha)
    bloques = [f"Te cuento sobre el programa {titulo(ficha)}."]
    general = objetivo_general(ficha)
    if general:
        bloques.append(f"Objetivo: {general}")

    if ficha.modalidad:
        modalidad = f"Modalidad: {ficha.modalidad}."
        if ficha.descripcion_modalidad:
            modalidad += f" {ficha.descripcion_modalidad}"
        if ficha.horario_general:
            modalidad += f"\nHorario: {ficha.horario_general}"
        bloques.append(modalidad)

    # Fechas y duración, con lo que haya: la duración se da aunque no haya fecha.
    cuando = [describir_fechas(ficha).texto] if ficha.fecha_inicio else []
    duracion = describir_duracion(ficha)
    if duracion:
        cuando.append(duracion)
    if cuando:
        bloques.append(" ".join(cuando))

    if ficha.modulos:
        bloques.append(f"Contenido académico:\n{lista_modulos(ficha)}")

    if ficha.planes:
        bloques.append("Inversión:\n" + "\n".join(lineas_inversion(ficha)))

    bloques.append(f"También puedo contarte sobre {unir_opciones(temas_disponibles(ficha))}.")
    if any(m.tipo == "brochure" for m in ficha.materiales):
        bloques.append("Si quieres el brochure del programa, pídemelo y te lo envío.")
    return Parte("respondida", "\n\n".join(bloques))


def temas_disponibles(ficha: FichaConvocatoria) -> list[str]:
    """Lo que se ofrece contar después de la información general: solo lo que el
    programa tiene registrado (los requisitos y pasos son institucionales)."""
    temas = []
    if ficha.perfil_egreso:
        temas.append("el perfil de egreso")
    if any(m.docentes for m in ficha.modulos):
        temas.append("los docentes")
    if ficha.cuentas or ficha.qrs:
        temas.append("las formas de pago")
    temas.append("los requisitos y pasos para inscribirte")
    if ficha.modulos:
        temas.append("el contenido académico")
    return temas


def describir_docentes_nombrados(ficha: FichaConvocatoria, nombres: list[str]) -> Parte:
    """Respuesta cuando el mensaje nombra a uno o más docentes: qué dicta cada uno."""
    lineas = []
    for nombre in nombres:
        modulos = [m for m in ficha.modulos if nombre in m.docentes]
        lineas.append(f"{nombre} dicta {unir_titulos(modulos)}.")
    return Parte("respondida", "\n".join(lineas))


def unir_titulos(modulos: list[ModuloResumen]) -> str:
    # Solo un módulo se nombra con su número; un diplomado o el trabajo final, por su
    # nombre (el tipo es de un catálogo modificable: migración 18).
    titulos = [
        f"el módulo {m.orden}, «{m.nombre}»" if m.tipo == "modulo" else f"el «{m.nombre}»"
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
        return sin_informacion(ficha.contacto)
    return Parte("respondida", "\n\n".join(bloques))


SIN_PROGRAMAS = "En este momento no tenemos programas publicados."


def menu_programas(vigentes: list[ConvocatoriaVigente]) -> str:
    """«1. Diplomado en … (5.ª versión) · inscripciones abiertas»."""
    return "\n".join(
        f"{i}. {v.programa} ({v.numero_version}.ª versión) · "
        f"{ETIQUETAS_ESTADO.get(v.estado_oferta, v.estado_oferta)}"
        for i, v in enumerate(vigentes, 1)
    )


def describir_programas(vigentes: list[ConvocatoriaVigente]) -> Parte:
    """La oferta con el estado de cada programa (decisión del 08/12/2026)."""
    if not vigentes:
        return Parte("informacion_insuficiente", SIN_PROGRAMAS)
    return Parte(
        "respondida",
        f"Estos son nuestros programas de posgrado:\n{menu_programas(vigentes)}\n\n"
        "Escribe el número o el nombre del que te interesa.",
        con_cierre=False,
    )


def describir_ubicacion(ficha: FichaConvocatoria) -> Parte:
    """«¿Dónde son las clases?»: la modalidad y el horario; si hay clases presenciales,
    también la sede."""
    parte = describir_modalidad(ficha)
    if parte.estado == "respondida" and ficha.modalidad != "virtual" and ficha.sede:
        return Parte("respondida", f"{parte.texto}\nSede: {ficha.sede}.")
    return parte


def describir_cierre_inscripciones(ficha: FichaConvocatoria) -> Parte:
    """«¿Hasta cuándo puedo inscribirme?»: no hay una fecha de cierre registrada; se
    responde con el estado de la inscripción y la fecha de inicio."""
    if ficha.fecha_inicio is None:
        return Parte("respondida", "Las inscripciones están abiertas.")
    return Parte(
        "respondida",
        f"Las inscripciones están abiertas y el programa inicia el {formatear_fecha(ficha.fecha_inicio)}.",
    )


# Decisión del 30/11/2026: se informa el porcentaje; el monto final no se calcula.
# Desde el 08/12/2026 tampoco se agrega un aviso sobre quién confirma el monto. Desde la
# migración 24, si se suma al pago al contado lo dice la descripción del descuento.


def describir_descuento(descuento: Descuento, con_perfil: bool) -> str:
    quien = f" (perfil «{descuento.perfil_nombre or 'Todos los perfiles'}»)" if con_perfil else ""
    texto = f"{descuento.nombre}{quien}: {formatear_porcentaje(descuento.porcentaje)} de descuento."
    if descuento.descripcion:
        texto += f" {descuento.descripcion.strip()}"
    return f"• {texto}"


def describir_descuento_contado(descuento: Descuento) -> str:
    """«• Pago al contado: 8 % de descuento, para todos los perfiles. …» Tal como está en
    la base: el monto con el descuento no se calcula (decisión del 09/12/2026)."""
    porcentaje = formatear_porcentaje(descuento.porcentaje)
    texto = f"• {descuento.nombre}: {porcentaje} de descuento, para todos los perfiles."
    if descuento.descripcion:
        texto += f" {descuento.descripcion.strip()}"
    return texto


def describir_descuentos(
    ficha: FichaConvocatoria, perfil: str | None, solo_contado: bool = False
) -> Parte:
    """Descuentos del perfil por el que se pregunta, si se conoce; si no, todos los
    vigentes. El del pago al contado vale para todos y va primero; con solo_contado
    («¿hay descuento por pronto pago?»), va solo."""
    contado = [describir_descuento_contado(d) for d in ficha.descuentos if d.para_todos]
    if solo_contado:
        if not contado:
            return sin_informacion(ficha.contacto)
        return Parte("respondida", "\n".join(["Este es el descuento por pago al contado:", *contado]))
    if not ficha.descuentos:
        return sin_informacion(ficha.contacto)

    por_perfil = [d for d in ficha.descuentos if not d.para_todos]
    propios = [d for d in por_perfil if d.perfil == perfil]
    if propios:
        lineas = [describir_descuento(d, con_perfil=False) for d in propios]
        texto = f"Con el perfil «{propios[0].perfil_nombre}» tienes estos descuentos:"
    else:
        lineas = [describir_descuento(d, con_perfil=True) for d in por_perfil]
        texto = "Estos son los descuentos vigentes según tu perfil:"
        if perfil is not None and por_perfil:
            texto = f"Tu perfil no tiene un descuento propio. {texto}"
    return Parte("respondida", "\n".join([texto, *contado, *lineas]))
