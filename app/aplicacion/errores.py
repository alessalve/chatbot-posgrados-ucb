"""Errores que los adaptadores de salida lanzan y los de entrada traducen.

Los adaptadores convierten las excepciones de su tecnología (psycopg, HTTP) en
estas, así la API responde un 503 sin conocer qué base o modelo hay detrás.
"""


class ServicioNoDisponible(RuntimeError):
    """Un servicio externo no respondió."""


class BaseDeDatosNoDisponible(ServicioNoDisponible):
    pass


class BusquedaNoDisponible(ServicioNoDisponible):
    pass


class GeneracionNoDisponible(ServicioNoDisponible):
    pass


class ChatOcupado(RuntimeError):
    """No se consiguió turno para atender el mensaje dentro de la espera máxima."""


class CorreoNoDisponible(ServicioNoDisponible):
    """El servidor de correo no aceptó el mensaje."""
