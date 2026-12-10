"""Derivación de consultas a una persona y registro de interesados desde el chat.

- Una parte con `derivacion` (por ejemplo, una consulta académica que las descripciones
  no permiten confirmar, o un pedido de atención humana) crea una consulta pendiente
  para el coordinador.
- Si la persona todavía no dejó sus datos, el chatbot los pide diciendo para qué.
  Entregarlos es la aceptación (decisión del 30/11/2026): no hay otra pregunta.
- Con los datos se registra a la persona, se le asocian sus consultas abiertas y su
  interés en el programa de la conversación.
"""

from typing import Literal

from app.aplicacion.chat.interpretacion import declina_datos, extraer_nombre, extraer_telefono
from app.aplicacion.formato import formatear_telefono
from app.aplicacion.puertos import RegistroInteresados
from app.aplicacion.respuestas import Parte
from app.dominio.conversacion import Conversacion

Intencion = Literal["derivacion", "interes_actual", "interes_futura"]

# Textos de respaldo: la parte derivada normalmente trae su propio texto con el contacto.
DERIVADA = {
    "fuera_de_limite": "Esa consulta debe responderla una persona, así que la derivé.",
    "atencion_humana": "Derivé tu consulta para que te atienda una persona.",
}
# Decisión del 08/12/2026: los datos se registran para el panel (el coordinador o el
# responsable académico ve los de sus programas y decide si escribe por WhatsApp).
# Los textos no prometen que alguien escribirá ni que la consulta se responderá.
RESPONDERA = "Tus datos ya están en la lista de personas interesadas."
PEDIR_DATOS = {
    "derivacion": "Si me dejas tu nombre{y_numero}, registro tus datos en la lista de personas interesadas.",
    "interes_actual": "Para registrar tu interés en este programa, ¿me compartes tu nombre{y_numero}?",
    "interes_futura": "Para registrar tu interés en la próxima versión, ¿me compartes tu nombre{y_numero}?",
}
INTERES_REGISTRADO = {
    "actual": "Listo, registré tu interés en este programa.",
    "futura": "Listo, registré tu interés en la próxima versión.",
}
FALTA_TELEFONO = "¿Me compartes también tu número de celular? Por ejemplo: 71234567."
FALTA_NOMBRE = "¿Me dices también tu nombre?"
NO_GUARDADO = "Está bien, no guardé tus datos."


def pedir_contacto(conversacion: Conversacion, intencion: Intencion) -> Parte:
    """Pide los datos diciendo para qué. En WhatsApp el número ya se conoce."""
    conversacion.preguntar("datos_contacto", [intencion])
    y_numero = "" if conversacion.telefono_del_canal() else " y tu número de celular"
    return Parte("aclaracion_requerida", PEDIR_DATOS[intencion].format(y_numero=y_numero))


def aplicar_derivaciones(
    registro: RegistroInteresados,
    conversacion: Conversacion,
    partes: list[Parte],
    texto: str,
    mensaje_id: int | None,
    temas: list[str],
) -> list[Parte]:
    """Si alguna parte corresponde a una persona, registra una consulta pendiente
    (una por mensaje) y cambia su texto por el aviso de derivación."""
    derivadas = [p for p in partes if p.derivacion is not None]
    if not derivadas:
        return partes

    derivacion = derivadas[0].derivacion
    registro.crear_consulta(
        conversacion.id,
        mensaje_id,
        conversacion.interesado_id,
        conversacion.convocatoria_id,
        texto,
        {"convocatoria_id": conversacion.convocatoria_id, "perfil": conversacion.perfil, "temas": temas},
        derivacion.motivo,
        derivacion.area,
    )

    resultado = []
    for parte in partes:
        if parte.derivacion is None:
            resultado.append(parte)
            continue
        aviso = parte.texto or DERIVADA[parte.derivacion.motivo]
        if conversacion.interesado_id is not None:
            aviso = f"{aviso} {RESPONDERA}"
        resultado.append(Parte("derivada", aviso))

    # Sin datos de contacto, se piden, salvo que ya haya otra pregunta en curso
    # (por ejemplo, el menú de perfiles): una pregunta a la vez.
    if conversacion.interesado_id is None and conversacion.pendiente is None:
        resultado.append(pedir_contacto(conversacion, "derivacion"))
    return resultado


def registrar_interes(
    registro: RegistroInteresados,
    conversacion: Conversacion,
    convocatoria_id: int,
    momento: Literal["actual", "futura"],
) -> Parte:
    """«Avísenme de la próxima versión»: se registra si ya se conoce a la persona;
    si no, primero se piden sus datos."""
    if conversacion.interesado_id is None:
        return pedir_contacto(conversacion, f"interes_{momento}")
    registro.registrar_interes(conversacion.interesado_id, convocatoria_id, conversacion.perfil, momento)
    return Parte("respondida", INTERES_REGISTRADO[momento])


def responder_datos_contacto(
    registro: RegistroInteresados,
    conversacion: Conversacion,
    texto: str,
    intencion: Intencion,
) -> list[Parte] | None:
    """Respuesta a «¿me compartes tu nombre y tu celular?». Devuelve None si el
    mensaje no son datos de contacto (por ejemplo, otra pregunta): entonces el chat
    lo atiende como un mensaje nuevo."""
    if declina_datos(texto):
        return [Parte("respondida", NO_GUARDADO)]

    escrito = extraer_telefono(texto)
    nombre = extraer_nombre(texto)
    # Si el mensaje no trae ni nombre ni número, es otra cosa (una pregunta nueva).
    if escrito is None and nombre is None:
        return None
    telefono = escrito or conversacion.telefono_del_canal()
    if telefono is None or nombre is None:
        conversacion.preguntar("datos_contacto", [intencion])
        return [Parte("aclaracion_requerida", FALTA_TELEFONO if telefono is None else FALTA_NOMBRE)]

    interesado_id = registro.guardar_contacto(nombre, telefono, conversacion.canal)
    conversacion.identificar(interesado_id)
    registro.vincular_consultas(conversacion.id, interesado_id)
    if conversacion.convocatoria_id is not None:
        momento = "futura" if intencion == "interes_futura" else "actual"
        registro.registrar_interes(interesado_id, conversacion.convocatoria_id, conversacion.perfil, momento)

    medio = "" if conversacion.telefono_del_canal() else f" ({formatear_telefono(telefono)})"
    return [Parte("respondida", f"¡Gracias, {nombre}! Registré tus datos{medio} en la lista de personas interesadas.")]
