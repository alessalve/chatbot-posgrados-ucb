from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException

from app.aplicacion.errores import BaseDeDatosNoDisponible, ChatOcupado, ServicioNoDisponible


@contextmanager
def servicios_disponibles() -> Iterator[None]:
    """Traduce los errores de la aplicación a códigos HTTP: 429 si no hubo turno
    dentro de la espera máxima; 503 si PostgreSQL u Ollama no responden."""
    try:
        yield
    except ChatOcupado as error:
        raise HTTPException(429, str(error)) from error
    except BaseDeDatosNoDisponible as error:
        raise HTTPException(503, "La base de datos no está disponible.") from error
    except ServicioNoDisponible as error:
        raise HTTPException(503, "El servicio local de Ollama no pudo responder.") from error
