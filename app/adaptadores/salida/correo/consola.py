"""Correo de desarrollo: escribe el mensaje en el registro del servidor en lugar de
enviarlo. Así se puede probar la activación sin un servidor SMTP.

No se usa en producción: ahí el enlace de activación quedaría en los registros.
"""

import logging

registro = logging.getLogger("app.correo")


class CorreoEnConsola:
    def enviar(self, destinatario: str, asunto: str, cuerpo: str) -> None:
        registro.info("Correo para %s\nAsunto: %s\n\n%s\n", destinatario, asunto, cuerpo)
