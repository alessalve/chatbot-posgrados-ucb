"""Perfiles de postulante y pasos del procedimiento de inscripción."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PerfilPostulante:
    codigo: str
    nombre: str
    descripcion: str | None = None


@dataclass(frozen=True)
class PasoProcedimiento:
    orden: int
    instruccion: str
    perfiles: list[str]  # vacío: aplica a todos los perfiles


def pasos_del_perfil(pasos: list[PasoProcedimiento], perfil: str) -> list[PasoProcedimiento]:
    """Pasos que debe seguir un perfil. Un paso sin perfiles asignados aplica a todos."""
    return [paso for paso in pasos if not paso.perfiles or perfil in paso.perfiles]
