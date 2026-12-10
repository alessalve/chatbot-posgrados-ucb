"""Texto de la respuesta cuando el chatbot no tiene la información pedida.

No se dice «está por confirmar» ni se explica qué dato falta: se responde con lo que
hay y, si no hay nada que coincida, se entrega el contacto (regla en app/dominio/contacto.py).
"""

from app.aplicacion.formato import formatear_telefono
from app.aplicacion.respuestas import Parte
from app.dominio.contacto import Contacto

CONTACTO_GENERAL = "la coordinación de posgrado"


def describir_contacto(contacto: Contacto | None) -> str:
    """«Coordinador de Ejemplo (coordinador de consultas del departamento, +591 70000000)»."""
    if contacto is None:
        return CONTACTO_GENERAL
    cargo = contacto.cargo
    if contacto.telefono:
        cargo += f", {formatear_telefono(contacto.telefono)}"
    return f"{contacto.nombre} ({cargo})"


def fuera_de_alcance(contacto: Contacto | None) -> str:
    return f"Esa información está fuera de mi alcance. Puedes consultarla con {describir_contacto(contacto)}."


def contacto_academico(contacto: Contacto | None) -> str:
    """Se agrega a toda respuesta sobre contenidos de los módulos (decisión del
    09/12/2026): el chat confirma lo que dicen las descripciones; lo más profundo lo
    atiende el responsable académico del programa o, si no hay, el coordinador."""
    return (
        "Para consultas académicas más detalladas sobre los contenidos, puedes "
        f"comunicarte con {describir_contacto(contacto)}."
    )


def sin_informacion(contacto: Contacto | None) -> Parte:
    return Parte("informacion_insuficiente", fuera_de_alcance(contacto))
