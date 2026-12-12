"""Casos de uso de las personas interesadas (panel, etapa 7): listado, ficha, registro,
edición del seguimiento e inscripción.

Alcance: una persona se ve si tiene al menos un interés o una inscripción en un
programa del alcance de quien usa el panel; en su ficha solo aparecen esas filas. El
coordinador y el responsable académico hacen lo mismo, cada uno en su alcance
(decisión del 12/12/2026, migración 30). Fuera del alcance se responde «no existe».

Concurrencia: los datos de la persona y el seguimiento llevan revisión. Si otra
persona guardó mientras tanto, se rechaza (ConflictoDeRevision) en vez de pisarlo.
"""

from dataclasses import dataclass
from datetime import date

from app.aplicacion.panel.puertos import (
    FilaConvocatoria,
    FilaSeguimiento,
    FiltroSeguimiento,
    NuevaUnidadInteresados,
    Perfil,
    PersonaGuardada,
    Programa,
    Reloj,
    UnidadDeTrabajoInteresados,
)
from app.dominio.errores import ConflictoDeRevision, NoEncontrado, ReglaIncumplida
from app.dominio.interesados import DatosPersona, DatosSeguimiento, momento_de_confirmacion
from app.dominio.seguridad import Usuario

LIMITE_LISTADO = 500
# Una convocatoria en borrador todavía no se ofrece: nadie puede estar interesado en ella.
ESTADOS_SIN_INTERESADOS = frozenset({"borrador"})


@dataclass(frozen=True)
class Listado:
    filas: list[FilaSeguimiento]
    recortado: bool  # hay más de LIMITE_LISTADO filas: afinar el filtro
    programas: list[Programa]
    convocatorias: list[FilaConvocatoria]


@dataclass(frozen=True)
class FichaPersona:
    persona: PersonaGuardada
    filas: list[FilaSeguimiento]  # solo las del alcance
    perfiles: list[Perfil]  # activos, para confirmar una inscripción
    convocatorias: list[FilaConvocatoria]  # donde se le puede registrar un interés nuevo


def no_encontrada() -> NoEncontrado:
    return NoEncontrado("La persona no existe o no está a tu cargo.")


def convocatorias_con_oferta(unidad: UnidadDeTrabajoInteresados, actor: Usuario) -> list[FilaConvocatoria]:
    return [c for c in unidad.convocatorias.listar(actor.programas, None, None)
            if c.estado not in ESTADOS_SIN_INTERESADOS]


def exigir_convocatoria(unidad: UnidadDeTrabajoInteresados, actor: Usuario, convocatoria_id: int,
                        permiso) -> int:
    """La convocatoria debe existir, estar en el alcance y ofrecerse. Devuelve su programa."""
    convocatoria = unidad.convocatorias.buscar(convocatoria_id)
    if convocatoria is None:
        raise NoEncontrado("La convocatoria no existe o no está a tu cargo.")
    actor.exigir_permiso_sobre(permiso, convocatoria.programa_id)
    if convocatoria.estado in ESTADOS_SIN_INTERESADOS:
        raise ReglaIncumplida("La convocatoria está en borrador: todavía no tiene interesados.")
    return convocatoria.programa_id


def perfil_activo(perfiles: list[Perfil], perfil_id: int | None) -> int:
    if perfil_id is None or not any(p.id == perfil_id and p.activo for p in perfiles):
        raise ReglaIncumplida("Elige el perfil con el que se inscribe.")
    return perfil_id


class ServiciosInteresados:
    def __init__(self, nueva_unidad: NuevaUnidadInteresados, reloj: Reloj):
        self.nueva_unidad = nueva_unidad
        self.reloj = reloj

    # --- Lectura ------------------------------------------------------------------------------

    def listar(self, actor: Usuario, filtro: FiltroSeguimiento) -> Listado:
        actor.exigir_permiso("ver_interesados")
        with self.nueva_unidad() as unidad:
            filas = unidad.interesados.listar(actor.programas, filtro)
            return Listado(filas[:LIMITE_LISTADO], len(filas) > LIMITE_LISTADO,
                           unidad.programas.listar(actor.programas), convocatorias_con_oferta(unidad, actor))

    def ficha(self, actor: Usuario, interesado_id: int) -> FichaPersona:
        actor.exigir_permiso("ver_interesados")
        with self.nueva_unidad() as unidad:
            persona, filas = self._persona(unidad, actor, interesado_id)
            return FichaPersona(persona, filas, [p for p in unidad.interesados.perfiles() if p.activo],
                                convocatorias_con_oferta(unidad, actor))

    def formulario_registro(self, actor: Usuario) -> list[FilaConvocatoria]:
        actor.exigir_permiso("editar_interesados")
        with self.nueva_unidad() as unidad:
            return convocatorias_con_oferta(unidad, actor)

    # --- Escritura ----------------------------------------------------------------------------

    def registrar(self, actor: Usuario, datos: DatosPersona, convocatoria_id: int,
                  seguimiento: DatosSeguimiento) -> int:
        """Una persona que se contactó por otro medio (por teléfono, en persona). Queda con
        origen «panel» y con el consentimiento de seguimiento: dio sus datos para eso."""
        actor.exigir_permiso("editar_interesados")
        datos, seguimiento = datos.validados(), seguimiento.validados()
        with self.nueva_unidad() as unidad:
            exigir_convocatoria(unidad, actor, convocatoria_id, "editar_interesados")
            if unidad.interesados.por_telefono([datos.telefono]):
                raise ReglaIncumplida("Ya hay una persona registrada con ese celular. Búscala en el listado "
                                      "y agrégale el interés desde su ficha.")
            interesado_id = unidad.interesados.crear_persona(datos, "panel")
            unidad.interesados.crear_interes(interesado_id, convocatoria_id, seguimiento, None)
            unidad.interesados.consentir_seguimiento(interesado_id, "panel")
            unidad.confirmar()
        return interesado_id

    def editar_persona(self, actor: Usuario, interesado_id: int, revision: int, datos: DatosPersona) -> None:
        actor.exigir_permiso("editar_interesados")
        datos = datos.validados()
        with self.nueva_unidad() as unidad:
            persona, _ = self._persona(unidad, actor, interesado_id)
            otra = unidad.interesados.por_telefono([datos.telefono]).get(datos.telefono)
            if otra is not None and otra.id != interesado_id:
                raise ReglaIncumplida("Ese celular ya es de otra persona registrada.")
            if not unidad.interesados.actualizar_persona(interesado_id, revision, datos):
                raise ConflictoDeRevision()
            unidad.confirmar()

    def agregar_interes(self, actor: Usuario, interesado_id: int, convocatoria_id: int,
                        seguimiento: DatosSeguimiento) -> None:
        actor.exigir_permiso("editar_interesados")
        seguimiento = seguimiento.validados()
        with self.nueva_unidad() as unidad:
            self._persona(unidad, actor, interesado_id)
            exigir_convocatoria(unidad, actor, convocatoria_id, "editar_interesados")
            if any(f.convocatoria_id == convocatoria_id and f.interes_id
                   for f in unidad.interesados.filas_de([interesado_id])):
                raise ReglaIncumplida("La persona ya tiene registrado su interés en esa convocatoria.")
            unidad.interesados.crear_interes(interesado_id, convocatoria_id, seguimiento, None)
            unidad.confirmar()

    def editar_seguimiento(self, actor: Usuario, interesado_id: int, interes_id: int, revision: int,
                           seguimiento: DatosSeguimiento) -> None:
        actor.exigir_permiso("editar_interesados")
        seguimiento = seguimiento.validados()
        with self.nueva_unidad() as unidad:
            fila = self._fila(unidad, actor, interesado_id, lambda f: f.interes_id == interes_id)
            if not unidad.interesados.actualizar_interes(interes_id, revision, seguimiento, fila.perfil_interes_id):
                raise ConflictoDeRevision()
            unidad.confirmar()

    def confirmar_inscripcion(self, actor: Usuario, interesado_id: int, convocatoria_id: int,
                              perfil_id: int | None, fecha: date | None) -> None:
        actor.exigir_permiso("confirmar_inscripciones")
        with self.nueva_unidad() as unidad:
            fila = self._fila(unidad, actor, interesado_id, lambda f: f.convocatoria_id == convocatoria_id)
            perfil_id = perfil_activo(unidad.interesados.perfiles(), perfil_id)
            momento = momento_de_confirmacion(fecha, self.reloj.ahora())
            if fila.inscripcion_id is not None:
                raise ReglaIncumplida("La inscripción ya está confirmada.")
            unidad.interesados.confirmar_inscripcion(interesado_id, convocatoria_id, perfil_id, actor.id, momento)
            unidad.confirmar()

    def retirar_inscripcion(self, actor: Usuario, interesado_id: int, convocatoria_id: int) -> None:
        actor.exigir_permiso("confirmar_inscripciones")
        with self.nueva_unidad() as unidad:
            fila = self._fila(unidad, actor, interesado_id, lambda f: f.convocatoria_id == convocatoria_id)
            if fila.inscripcion_id is None:
                raise ReglaIncumplida("La persona no tiene una inscripción vigente en esa convocatoria.")
            unidad.interesados.retirar_inscripcion(fila.inscripcion_id, self.reloj.ahora())
            unidad.confirmar()

    # --- Pasos con nombre propio ----------------------------------------------------------------

    @staticmethod
    def _persona(unidad: UnidadDeTrabajoInteresados, actor: Usuario,
                 interesado_id: int) -> tuple[PersonaGuardada, list[FilaSeguimiento]]:
        persona = unidad.interesados.persona(interesado_id)
        filas = [f for f in unidad.interesados.filas_de([interesado_id]) if f.programa_id in actor.programas]
        if persona is None or not filas:
            raise no_encontrada()
        return persona, filas

    def _fila(self, unidad: UnidadDeTrabajoInteresados, actor: Usuario, interesado_id: int,
              condicion) -> FilaSeguimiento:
        _, filas = self._persona(unidad, actor, interesado_id)
        fila = next((f for f in filas if condicion(f)), None)
        if fila is None:
            raise NoEncontrado("Ese registro no existe o no está a tu cargo.")
        return fila
