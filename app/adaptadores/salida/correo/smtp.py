"""Correo por SMTP (servidor institucional), con STARTTLS: la conexión se cifra antes
de enviar el usuario, la contraseña y el mensaje."""

import smtplib
import ssl
from email.message import EmailMessage

from app.aplicacion.errores import CorreoNoDisponible


class CorreoSmtp:
    def __init__(self, servidor: str, puerto: int, usuario: str, contrasena: str, remitente: str):
        self.servidor = servidor
        self.puerto = puerto
        self.usuario = usuario
        self.contrasena = contrasena
        self.remitente = remitente

    def enviar(self, destinatario: str, asunto: str, cuerpo: str) -> None:
        mensaje = EmailMessage()
        mensaje["From"] = self.remitente
        mensaje["To"] = destinatario
        mensaje["Subject"] = asunto
        mensaje.set_content(cuerpo)
        try:
            with smtplib.SMTP(self.servidor, self.puerto, timeout=15) as conexion:
                conexion.starttls(context=ssl.create_default_context())  # verifica el certificado
                if self.usuario:
                    conexion.login(self.usuario, self.contrasena)
                conexion.send_message(mensaje)
        except (OSError, smtplib.SMTPException) as error:
            raise CorreoNoDisponible("El servidor de correo no aceptó el mensaje.") from error
