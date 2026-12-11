"""Casos de uso de programas y convocatorias (coordinador y responsable académico).

Cada operación comprueba el permiso **sobre el programa**: el rol debe tenerlo y el
programa debe estar en el alcance de la persona. Si no está, se responde como si
no existiera (NoEncontrado), así no se revela qué hay en otras carreras.
"""

from dataclasses import dataclass

from app.aplicacion.panel.puertos import (
    Convocatoria,
    FilaConvocatoria,
    LugarDePrograma,
    NuevaUnidadConvocatorias,
    Persona,
    Programa,
    ProgramaConResponsables,
    UnidadDeTrabajoConvocatorias,
)
from app.dominio.convocatorias import (
    TRANSICIONES,
    DatosConvocatoria,
    DatosPrograma,
    EstadoActual,
    exigir_transicion,
    exigir_version_editable,
    faltantes,
)
from app.dominio.errores import ConflictoDeRevision, NoEncontrado, ReglaIncumplida
from app.dominio.oferta import EstadoOferta
from app.dominio.seguridad import Usuario


@dataclass(frozen=True)
class Destino:
    """Un estado al que la convocatoria puede pasar, con lo que le falta (vacío: se puede ya)."""

    estado: EstadoOferta
    falta: list[str]


@dataclass(frozen=True)
class Ficha:
    convocatoria: Convocatoria
    destinos: list[Destino]

    @property
    def se_puede_eliminar(self) -> bool:
        c = self.convocatoria
        return c.estado == "borrador" and c.cantidad_intereses == 0 and c.cantidad_inscripciones == 0


@dataclass(frozen=True)
class Formulario:
    """Lo que necesita el formulario de una convocatoria nueva."""

    programas: list[Programa]
    datos: DatosConvocatoria


# Al editar una convocatoria publicada se exige lo mismo que para llegar a su estado.
REQUISITO_AL_EDITAR: dict[EstadoOferta, EstadoOferta] = {
    "programada": "programada",
    "inscripciones_abiertas": "inscripciones_abiertas",
    "inscripciones_cerradas": "programada",
    "en_curso": "programada",
}


def estado_actual(convocatoria: Convocatoria) -> EstadoActual:
    return EstadoActual(convocatoria.estado, convocatoria.datos, convocatoria.tiene_plan_de_pago,
                        convocatoria.cantidad_modulos)


class ServiciosConvocatorias:
    def __init__(self, nueva_unidad: NuevaUnidadConvocatorias):
        self.nueva_unidad = nueva_unidad

    # --- Lectura ----------------------------------------------------------------------------

    def listar(self, actor: Usuario, programa_id: int | None = None,
               estado: EstadoOferta | None = None) -> list[FilaConvocatoria]:
        actor.exigir_permiso("editar_programa")
        with self.nueva_unidad() as unidad:
            return unidad.convocatorias.listar(actor.programas, programa_id, estado)

    def programas(self, actor: Usuario) -> list[Programa]:
        actor.exigir_permiso("editar_programa")
        with self.nueva_unidad() as unidad:
            return unidad.programas.listar(actor.programas)

    def ficha(self, actor: Usuario, convocatoria_id: int) -> Ficha:
        with self.nueva_unidad() as unidad:
            convocatoria = self._convocatoria(unidad, actor, "editar_programa", convocatoria_id)
        actual = estado_actual(convocatoria)
        destinos = [Destino(d, faltantes(actual, d)) for d in TRANSICIONES[convocatoria.estado]]
        return Ficha(convocatoria, destinos)

    def formulario_nueva(self, actor: Usuario, programa_id: int | None) -> Formulario:
        """Sugiere la siguiente versión y la sede de la última convocatoria del programa."""
        actor.exigir_permiso("registrar_programa")
        with self.nueva_unidad() as unidad:
            programas = unidad.programas.listar(actor.programas)
            if programa_id is None or programa_id not in actor.programas:
                return Formulario(programas, DatosConvocatoria(None, None))
            datos = DatosConvocatoria(unidad.convocatorias.siguiente_version(programa_id),
                                      unidad.convocatorias.ultima_sede(programa_id))
            return Formulario(programas, datos)

    # --- Escritura ----------------------------------------------------------------------------

    def crear(self, actor: Usuario, programa_id: int, datos: DatosConvocatoria) -> int:
        actor.exigir_permiso_sobre("registrar_programa", programa_id)
        datos = datos.validados()
        with self.nueva_unidad() as unidad:
            self._exigir_version_libre(unidad, programa_id, datos.numero_version)
            convocatoria_id = unidad.convocatorias.crear(programa_id, datos)
            unidad.confirmar()
        return convocatoria_id

    def editar(self, actor: Usuario, convocatoria_id: int, revision: int, datos: DatosConvocatoria) -> None:
        datos = datos.validados()
        with self.nueva_unidad() as unidad:
            anterior = self._convocatoria(unidad, actor, "editar_programa", convocatoria_id)
            exigir_version_editable(anterior.estado, anterior.datos.numero_version, datos.numero_version)
            self._exigir_version_libre(unidad, anterior.programa_id, datos.numero_version, convocatoria_id)
            exigido = REQUISITO_AL_EDITAR.get(anterior.estado)
            if exigido:
                # Publicada, no puede quedar sin lo que el chat necesita responder en su estado.
                lista = faltantes(EstadoActual(anterior.estado, datos, anterior.tiene_plan_de_pago,
                                               anterior.cantidad_modulos), exigido)
                if lista:
                    raise ReglaIncumplida(f"En el estado actual no puede faltar: {', '.join(lista)}.")
            if not unidad.convocatorias.actualizar(convocatoria_id, revision, datos):
                raise ConflictoDeRevision()
            unidad.confirmar()

    def cambiar_estado(self, actor: Usuario, convocatoria_id: int, revision: int, destino: EstadoOferta) -> None:
        with self.nueva_unidad() as unidad:
            convocatoria = self._convocatoria(unidad, actor, "publicar_convocatoria", convocatoria_id)
            if convocatoria.revision != revision:
                raise ConflictoDeRevision()
            exigir_transicion(estado_actual(convocatoria), destino)
            if not unidad.convocatorias.cambiar_estado(convocatoria_id, revision, destino):
                raise ConflictoDeRevision()
            unidad.confirmar()

    def duplicar(self, actor: Usuario, convocatoria_id: int) -> tuple[int, int]:
        """Crea la siguiente versión. Devuelve su id y su número de versión."""
        with self.nueva_unidad() as unidad:
            origen = self._convocatoria(unidad, actor, "duplicar_programa", convocatoria_id)
            numero = unidad.convocatorias.siguiente_version(origen.programa_id)
            nueva_id = unidad.convocatorias.duplicar(convocatoria_id, numero)
            unidad.confirmar()
        return nueva_id, numero

    def eliminar(self, actor: Usuario, convocatoria_id: int) -> str:
        """Solo un borrador sin interesados ni inscripciones (sección 5 del plan). Devuelve
        el nombre, para el aviso."""
        with self.nueva_unidad() as unidad:
            convocatoria = self._convocatoria(unidad, actor, "editar_programa", convocatoria_id)
            if convocatoria.estado != "borrador":
                raise ReglaIncumplida("Solo se elimina un borrador. Una convocatoria publicada se cancela "
                                      "o se finaliza, porque ya tiene historia.")
            if convocatoria.cantidad_intereses or convocatoria.cantidad_inscripciones:
                raise ReglaIncumplida("Tiene personas interesadas o inscritas: no se puede eliminar.")
            unidad.convocatorias.eliminar(convocatoria_id)
            unidad.confirmar()
        return f"{convocatoria.programa} (versión {convocatoria.datos.numero_version})"

    # --- Pasos con nombre propio ----------------------------------------------------------------

    @staticmethod
    def _convocatoria(unidad: UnidadDeTrabajoConvocatorias, actor: Usuario, permiso,
                      convocatoria_id: int) -> Convocatoria:
        actor.exigir_permiso(permiso)
        convocatoria = unidad.convocatorias.buscar(convocatoria_id)
        if convocatoria is None:
            raise NoEncontrado("La convocatoria no existe o no está a tu cargo.")
        actor.exigir_permiso_sobre(permiso, convocatoria.programa_id)
        return convocatoria

    @staticmethod
    def _exigir_version_libre(unidad: UnidadDeTrabajoConvocatorias, programa_id: int, numero: int,
                              salvo_id: int | None = None) -> None:
        if unidad.convocatorias.existe_version(programa_id, numero, salvo_id):
            raise ReglaIncumplida(f"El programa ya tiene una versión {numero}.")


class ServiciosProgramas:
    def __init__(self, nueva_unidad: NuevaUnidadConvocatorias):
        self.nueva_unidad = nueva_unidad

    def opciones(self, actor: Usuario) -> tuple[list[tuple[int, str]], list[LugarDePrograma]]:
        actor.exigir_permiso("registrar_programa")
        with self.nueva_unidad() as unidad:
            return unidad.programas.tipos(), unidad.programas.lugares_para(actor.id)

    def registrar(self, actor: Usuario, datos: DatosPrograma, departamento_id: int | None) -> int:
        """El programa queda en el alcance de quien lo registra: es de su carrera o de su
        departamento (vista alcance_programas)."""
        actor.exigir_permiso("registrar_programa")
        datos = datos.validados()
        with self.nueva_unidad() as unidad:
            lugar = next((l for l in unidad.programas.lugares_para(actor.id)
                          if (l.departamento_id, l.carrera_id) == (departamento_id, datos.carrera_id)), None)
            if lugar is None:
                raise ReglaIncumplida("Elige una carrera o un departamento de la lista.")
            if unidad.programas.existe_nombre(lugar.departamento_id, datos.nombre):
                raise ReglaIncumplida("Ya existe un programa con ese nombre en el departamento.")
            programa_id = unidad.programas.crear(lugar.departamento_id, datos)
            unidad.confirmar()
        return programa_id

    # --- Asignaciones (coordinador) ----------------------------------------------------------------

    def responsables(self, actor: Usuario) -> tuple[list[ProgramaConResponsables], list[Persona]]:
        actor.exigir_permiso("gestionar_asignaciones")
        with self.nueva_unidad() as unidad:
            return unidad.programas.con_responsables(actor.programas), unidad.programas.responsables_activos()

    def asignar(self, actor: Usuario, programa_id: int, usuario_id: int) -> None:
        actor.exigir_permiso_sobre("gestionar_asignaciones", programa_id)
        with self.nueva_unidad() as unidad:
            if usuario_id not in {p.id for p in unidad.programas.responsables_activos()}:
                raise ReglaIncumplida("Elige un responsable académico activo de la lista.")
            unidad.programas.asignar(usuario_id, programa_id)
            unidad.confirmar()

    def quitar(self, actor: Usuario, programa_id: int, usuario_id: int) -> None:
        actor.exigir_permiso_sobre("gestionar_asignaciones", programa_id)
        with self.nueva_unidad() as unidad:
            unidad.programas.quitar_asignacion(usuario_id, programa_id)
            unidad.confirmar()
