"""Perfiles de postulante, pasos del procedimiento de inscripción y requisitos."""

from dataclasses import dataclass

# Perfil de quien usa el diplomado como modalidad de titulación de su carrera.
PERFIL_TITULACION = "titulacion_diplomado"


@dataclass(frozen=True)
class PerfilPostulante:
    codigo: str
    nombre: str
    descripcion: str | None = None


@dataclass(frozen=True)
class PasoProcedimiento:
    orden: int
    instruccion: str


def pasos_del_perfil(
    institucionales: list[PasoProcedimiento],
    de_titulacion: list[PasoProcedimiento],
    perfil: str,
) -> list[PasoProcedimiento]:
    """Pasos que sigue un perfil.

    Los pasos de inscripción son institucionales: los sigue todo el mundo. Quien se
    titula con el diplomado sigue además los pasos de titulación de su carrera (la del
    programa), intercalados por su número de orden. Con el mismo orden, va primero el
    de la carrera: prepara lo que el paso institucional pide.
    """
    if perfil != PERFIL_TITULACION:
        return list(institucionales)
    todos = [(p.orden, 0, p) for p in de_titulacion] + [(p.orden, 1, p) for p in institucionales]
    return [paso for _, _, paso in sorted(todos, key=lambda t: (t[0], t[1]))]


@dataclass(frozen=True)
class RequisitoDocumento:
    documento: str
    detalle: str | None
    indispensable: bool
    plazo_entrega: str | None = None
    plantilla: str | None = None  # título de la plantilla que el chat adjunta (etapa 6)


def requisitos_por_condicion(
    requisitos: list[RequisitoDocumento],
) -> tuple[list[RequisitoDocumento], list[RequisitoDocumento]]:
    """Regla de los requisitos de inscripción (decidida el 03/12/2026).

    Todos los documentos son obligatorios. Sin uno indispensable, la inscripción no se
    acepta; los demás pueden entregarse después, dentro de su plazo si lo tienen.
    La base solo guarda si un documento es indispensable; el significado está aquí.
    Devuelve (indispensables, que pueden entregarse después).
    """
    indispensables = [r for r in requisitos if r.indispensable]
    despues = [r for r in requisitos if not r.indispensable]
    return indispensables, despues
