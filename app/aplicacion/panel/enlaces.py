"""Casos de uso de los enlaces: el grupo de WhatsApp de cada convocatoria y los enlaces
institucionales (formulario de inscripción y Normas Específicas de Postgrado).

- El grupo de estudiantes es **opcional** (decisión del 12/12/2026): cada coordinación
  decide si lo carga; no es requisito para abrir inscripciones. El chat no lo ofrece a
  nadie: se envía solo a los inscritos (etapa 8). Lo gestiona quien edita la convocatoria
  (`editar_programa` sobre su programa).
- Los institucionales los publica el chat a quien pregunta cómo inscribirse: solo el
  coordinador (`gestionar_configuracion`). Hay uno vigente de cada tipo.

Cambiar un enlace = retirar el vigente y registrar el nuevo, en la misma transacción: el
anterior no se borra, porque los envíos de invitaciones registran qué enlace se mandó
(sección 5 del plan).
"""

from app.aplicacion.panel.puertos import EnlaceRegistrado, NuevaUnidadArchivos, UnidadDeTrabajoArchivos
from app.aplicacion.panel.archivos import CONFIGURACION, _convocatoria
from app.dominio.archivos import ENLACES_INSTITUCIONALES, NOMBRES_ENLACE, TipoEnlace, validar_enlace
from app.dominio.errores import NoEncontrado, ReglaIncumplida
from app.dominio.seguridad import Usuario

GRUPO = "grupo_estudiantes"


class ServiciosEnlaces:
    def __init__(self, nueva_unidad: NuevaUnidadArchivos):
        self.nueva_unidad = nueva_unidad

    # --- Grupo de WhatsApp de una convocatoria ------------------------------------------------------

    def guardar_grupo(self, actor: Usuario, convocatoria_id: int, url: str | None) -> bool:
        """Devuelve False si el enlace ya era ese (no hay nada que cambiar)."""
        url = validar_enlace(GRUPO, url)
        with self.nueva_unidad() as unidad:
            _convocatoria(unidad, actor, convocatoria_id)
            cambiado = _reemplazar(unidad, convocatoria_id, GRUPO, url)
            unidad.confirmar()
        return cambiado

    def retirar_grupo(self, actor: Usuario, convocatoria_id: int) -> None:
        with self.nueva_unidad() as unidad:
            _convocatoria(unidad, actor, convocatoria_id)
            _retirar(unidad, convocatoria_id, GRUPO)
            unidad.confirmar()

    # --- Enlaces institucionales --------------------------------------------------------------------

    def institucionales(self, actor: Usuario) -> dict[TipoEnlace, EnlaceRegistrado | None]:
        actor.exigir_permiso(CONFIGURACION)
        with self.nueva_unidad() as unidad:
            return {tipo: unidad.enlaces_web.vigente(None, tipo) for tipo in ENLACES_INSTITUCIONALES}

    def guardar_institucional(self, actor: Usuario, tipo: str, url: str | None) -> bool:
        actor.exigir_permiso(CONFIGURACION)
        tipo = _institucional(tipo)
        url = validar_enlace(tipo, url)
        with self.nueva_unidad() as unidad:
            cambiado = _reemplazar(unidad, None, tipo, url)
            unidad.confirmar()
        return cambiado

    def retirar_institucional(self, actor: Usuario, tipo: str) -> None:
        """El chat deja de ofrecerlo desde la siguiente consulta."""
        actor.exigir_permiso(CONFIGURACION)
        tipo = _institucional(tipo)
        with self.nueva_unidad() as unidad:
            _retirar(unidad, None, tipo)
            unidad.confirmar()


# --- Pasos con nombre propio ------------------------------------------------------------------------


def _institucional(tipo: str) -> TipoEnlace:
    if tipo not in ENLACES_INSTITUCIONALES:
        raise NoEncontrado("Ese enlace no existe.")
    return tipo  # type: ignore[return-value]


def _reemplazar(unidad: UnidadDeTrabajoArchivos, convocatoria_id: int | None, tipo: TipoEnlace, url: str) -> bool:
    actual = unidad.enlaces_web.vigente(convocatoria_id, tipo)
    if actual is not None and actual.url == url:
        return False
    if actual is not None:
        unidad.enlaces_web.retirar(actual.id)  # primero: solo uno vigente (enlaces_vigente_unico)
    unidad.enlaces_web.crear(convocatoria_id, tipo, url)
    return True


def _retirar(unidad: UnidadDeTrabajoArchivos, convocatoria_id: int | None, tipo: TipoEnlace) -> None:
    actual = unidad.enlaces_web.vigente(convocatoria_id, tipo)
    if actual is None:
        raise ReglaIncumplida(f"No hay un enlace vigente de «{NOMBRES_ENLACE[tipo]}».")
    unidad.enlaces_web.retirar(actual.id)
