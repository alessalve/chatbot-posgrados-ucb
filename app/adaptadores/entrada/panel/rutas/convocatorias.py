"""Programas, convocatorias y asignaciones (coordinador y responsable académico).

Las rutas leen el formulario como texto, lo convierten a los tipos del dominio y
llaman al caso de uso. Permisos, alcance y reglas de publicación están en la
aplicación y en el dominio.
"""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Path, Request
from fastapi.responses import HTMLResponse, Response

from app.adaptadores.entrada.panel.sesion import Autenticacion
from app.adaptadores.entrada.panel.vistas import Vistas
from app.aplicacion.panel.convocatorias import ServiciosConvocatorias, ServiciosProgramas
from app.dominio.convocatorias import MODALIDADES, NOMBRES_ESTADO, DatosConvocatoria, DatosPrograma
from app.dominio.errores import ConflictoDeRevision, ReglaIncumplida
from app.dominio.oferta import EstadoOferta
from app.dominio.seguridad import Usuario

Campo = Annotated[str, Form()]
Id = Annotated[int, Path(gt=0, lt=2**63)]

# Lo que cambia en el chat con cada estado: se muestra antes de confirmar el cambio.
EFECTO_EN_EL_CHAT: dict[str, str] = {
    "programada": "El chat empezará a mostrarla como «próximamente», con su información básica "
                  "(objetivo, contenido, duración), pero todavía sin precio ni cómo inscribirse.",
    "inscripciones_abiertas": "El chat la ofrecerá con toda su información: fechas, precio, requisitos "
                              "y cómo inscribirse.",
    "inscripciones_cerradas": "El chat seguirá describiéndola, pero ya no explicará cómo inscribirse ni "
                              "cuánto pagar. Puedes volver a abrir las inscripciones después.",
    "en_curso": "El chat dirá que el programa está en curso y ya no explicará cómo inscribirse. "
                "Desde este estado ya no se pueden volver a abrir las inscripciones.",
    "finalizada": "El chat dejará de ofrecerla. Es un estado final: no se puede deshacer.",
    "cancelada": "El chat dejará de ofrecerla y dirá que fue cancelada. Es un estado final: no se puede deshacer.",
}

AVISO_CONFLICTO = ("Otra persona guardó cambios en esta convocatoria mientras la tenías abierta. "
                   "Tus cambios no se guardaron: revisa los datos actuales y vuelve a hacerlos.")


# --- Lectura del formulario -------------------------------------------------------------------


def entero(valor: str, campo: str) -> int | None:
    valor = valor.strip()
    if not valor:
        return None
    if not valor.isdigit() or len(valor) > 9:
        raise ReglaIncumplida(f"«{campo}» debe ser un número entero.")
    return int(valor)


def fecha(valor: str, campo: str) -> date | None:
    valor = valor.strip()
    if not valor:
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError:
        raise ReglaIncumplida(f"«{campo}» no es una fecha válida.") from None


def estado(valor: str) -> EstadoOferta | None:
    return valor if valor in NOMBRES_ESTADO else None  # type: ignore[return-value]


class FormularioConvocatoria:
    """Los campos del formulario, tal como llegan (texto)."""

    def __init__(self, numero_version: Campo = "", sede: Campo = "", modalidad: Campo = "",
                 descripcion_modalidad: Campo = "", publico_objetivo: Campo = "",
                 fecha_inicio: Campo = "", fecha_fin: Campo = "", horario: Campo = "",
                 objetivo: Campo = "", perfil_egreso: Campo = "", horas_academicas: Campo = "",
                 duracion: Campo = ""):
        self.texto = {k: v for k, v in locals().items() if k != "self"}

    def datos(self) -> DatosConvocatoria:
        t = self.texto
        return DatosConvocatoria(
            numero_version=entero(t["numero_version"], "Número de versión"),
            sede=t["sede"], modalidad=t["modalidad"], descripcion_modalidad=t["descripcion_modalidad"],
            publico_objetivo=t["publico_objetivo"],
            fecha_inicio=fecha(t["fecha_inicio"], "Fecha de inicio"),
            fecha_fin=fecha(t["fecha_fin"], "Fecha de conclusión"),
            horario=t["horario"], objetivo=t["objetivo"], perfil_egreso=t["perfil_egreso"],
            horas_academicas=entero(t["horas_academicas"], "Horas académicas"), duracion=t["duracion"],
        )


def como_texto(datos: DatosConvocatoria) -> dict[str, str]:
    """Para volver a llenar el formulario con lo guardado."""
    return {
        "numero_version": str(datos.numero_version or ""), "sede": datos.sede or "",
        "modalidad": datos.modalidad or "", "descripcion_modalidad": datos.descripcion_modalidad or "",
        "publico_objetivo": datos.publico_objetivo or "",
        "fecha_inicio": datos.fecha_inicio.isoformat() if datos.fecha_inicio else "",
        "fecha_fin": datos.fecha_fin.isoformat() if datos.fecha_fin else "",
        "horario": datos.horario or "", "objetivo": datos.objetivo or "",
        "perfil_egreso": datos.perfil_egreso or "",
        "horas_academicas": str(datos.horas_academicas or ""), "duracion": datos.duracion or "",
    }


def crear_router_convocatorias(vistas: Vistas, convocatorias: ServiciosConvocatorias,
                               programas: ServiciosProgramas, autenticacion: Autenticacion) -> APIRouter:
    router = APIRouter(prefix="/panel", include_in_schema=False)
    csrf = [Depends(vistas.csrf.exigir)]
    Actor = Annotated[Usuario, Depends(autenticacion.usuario)]
    Formulario = Annotated[FormularioConvocatoria, Depends()]
    contexto_comun = {"estados": NOMBRES_ESTADO, "efectos": EFECTO_EN_EL_CHAT,
                      "opciones_modalidad": [(m, m.capitalize()) for m in MODALIDADES]}

    # --- Convocatorias ---------------------------------------------------------------------------

    @router.get("/convocatorias")
    def lista(request: Request, actor: Actor, programa: str = "", estado_oferta: str = "") -> HTMLResponse:
        programa_id = int(programa) if programa.isdigit() and len(programa) < 10 else None
        filtro_estado = estado(estado_oferta)
        return vistas.pagina(request, "convocatorias/lista.html", {
            **contexto_comun,
            "filas": convocatorias.listar(actor, programa_id, filtro_estado),
            "opciones_programa": [(p.id, p.nombre) for p in convocatorias.programas(actor)],
            "filtro": {"programa": programa_id or "", "estado": filtro_estado or ""},
        })

    def pagina_nueva(request: Request, actor: Actor, programa_id: int | None, texto: dict[str, str],
                     error: str | None = None) -> HTMLResponse:
        formulario = convocatorias.formulario_nueva(actor, programa_id)
        return vistas.pagina(request, "convocatorias/nueva.html", {
            **contexto_comun, "opciones_programa": [(p.id, p.nombre) for p in formulario.programas],
            "programa_id": programa_id or "",
            "texto": texto or como_texto(formulario.datos),
            "mensajes": [{"tipo": "danger", "texto": error}] if error else [],
        }, estado=422 if error else 200)

    @router.get("/convocatorias/nueva")
    def nueva(request: Request, actor: Actor, programa: str = "") -> HTMLResponse:
        programa_id = int(programa) if programa.isdigit() and len(programa) < 10 else None
        return pagina_nueva(request, actor, programa_id, {})

    @router.post("/convocatorias", dependencies=csrf)
    def crear(request: Request, actor: Actor, formulario: Formulario, programa: Campo = "") -> Response:
        programa_id = int(programa) if programa.isdigit() and len(programa) < 10 else None
        try:
            if programa_id is None:
                raise ReglaIncumplida("Elige el programa.")
            convocatoria_id = convocatorias.crear(actor, programa_id, formulario.datos())
        except ReglaIncumplida as error:
            return pagina_nueva(request, actor, programa_id, formulario.texto, error.mensaje)
        return vistas.redirigir(f"/panel/convocatorias/{convocatoria_id}",
                                ["La convocatoria quedó guardada como borrador: el chat todavía no la muestra."])

    def pagina_ficha(request: Request, actor: Actor, convocatoria_id: int, texto: dict[str, str] | None = None,
                     revision: int | None = None, error: str | None = None) -> HTMLResponse:
        ficha = convocatorias.ficha(actor, convocatoria_id)
        return vistas.pagina(request, "convocatorias/ficha.html", {
            **contexto_comun, "ficha": ficha, "c": ficha.convocatoria,
            "texto": texto or como_texto(ficha.convocatoria.datos),
            "revision": revision or ficha.convocatoria.revision,
            "mensajes": [{"tipo": "danger", "texto": error}] if error else [],
        }, estado=422 if error else 200)

    @router.get("/convocatorias/{convocatoria_id}")
    def ver(request: Request, actor: Actor, convocatoria_id: Id) -> HTMLResponse:
        return pagina_ficha(request, actor, convocatoria_id)

    @router.post("/convocatorias/{convocatoria_id}", dependencies=csrf)
    def editar(request: Request, actor: Actor, convocatoria_id: Id, formulario: Formulario,
               revision: Campo = "") -> Response:
        try:
            convocatorias.editar(actor, convocatoria_id, entero(revision, "Revisión") or 0, formulario.datos())
        except ConflictoDeRevision:
            return vistas.redirigir(f"/panel/convocatorias/{convocatoria_id}", [AVISO_CONFLICTO], tipo="danger")
        except ReglaIncumplida as error:
            # Se vuelve a mostrar lo que escribió, con la revisión con la que empezó a editar.
            return pagina_ficha(request, actor, convocatoria_id, formulario.texto,
                                entero(revision, "Revisión"), error.mensaje)
        return vistas.redirigir(f"/panel/convocatorias/{convocatoria_id}", ["Cambios guardados."])

    @router.post("/convocatorias/{convocatoria_id}/estado", dependencies=csrf)
    def cambiar_estado(actor: Actor, convocatoria_id: Id, destino: Campo = "", revision: Campo = "") -> Response:
        ficha_url = f"/panel/convocatorias/{convocatoria_id}"
        nuevo = estado(destino)
        try:
            if nuevo is None:
                raise ReglaIncumplida("Elige un estado de la lista.")
            convocatorias.cambiar_estado(actor, convocatoria_id, entero(revision, "Revisión") or 0, nuevo)
        except ConflictoDeRevision:
            return vistas.redirigir(ficha_url, [AVISO_CONFLICTO], tipo="danger")
        except ReglaIncumplida as error:
            return vistas.redirigir(ficha_url, [error.mensaje], tipo="danger")
        return vistas.redirigir(ficha_url, [f"La convocatoria pasó a «{NOMBRES_ESTADO[nuevo]}»."])

    @router.post("/convocatorias/{convocatoria_id}/duplicar", dependencies=csrf)
    def duplicar(actor: Actor, convocatoria_id: Id) -> Response:
        nueva_id, numero = convocatorias.duplicar(actor, convocatoria_id)
        return vistas.redirigir(f"/panel/convocatorias/{nueva_id}", [
            f"Se creó la versión {numero} como borrador, con el contenido académico y el plan de pago "
            "de la anterior. Completa las fechas y revisa los datos antes de publicarla."])

    @router.post("/convocatorias/{convocatoria_id}/eliminar", dependencies=csrf)
    def eliminar(actor: Actor, convocatoria_id: Id) -> Response:
        try:
            nombre = convocatorias.eliminar(actor, convocatoria_id)
        except ReglaIncumplida as error:
            return vistas.redirigir(f"/panel/convocatorias/{convocatoria_id}", [error.mensaje], tipo="danger")
        return vistas.redirigir("/panel/convocatorias", [f"Se eliminó el borrador de {nombre}."])

    # --- Programas -----------------------------------------------------------------------------------

    def pagina_programa(request: Request, actor: Actor, texto: dict[str, str], error: str | None = None):
        tipos, lugares = programas.opciones(actor)
        return vistas.pagina(request, "convocatorias/programa.html", {
            "tipos": tipos, "lugares": lugares, "texto": texto,
            "mensajes": [{"tipo": "danger", "texto": error}] if error else [],
        }, estado=422 if error else 200)

    @router.get("/programas/nuevo")
    def nuevo_programa(request: Request, actor: Actor) -> HTMLResponse:
        return pagina_programa(request, actor, {})

    @router.post("/programas", dependencies=csrf)
    def registrar_programa(request: Request, actor: Actor, nombre: Campo = "", tipo: Campo = "",
                           lugar: Campo = "", area: Campo = "") -> Response:
        texto = {"nombre": nombre, "tipo": tipo, "lugar": lugar, "area": area}
        try:
            # `lugar` es «departamento:carrera», con la carrera vacía si es del departamento.
            departamento, _, carrera = lugar.partition(":")
            datos = DatosPrograma(nombre, entero(tipo, "Tipo de programa"), entero(carrera, "Carrera"), area)
            programa_id = programas.registrar(actor, datos, entero(departamento, "Departamento"))
        except ReglaIncumplida as error:
            return pagina_programa(request, actor, texto, error.mensaje)
        return vistas.redirigir(f"/panel/convocatorias/nueva?programa={programa_id}",
                                ["Programa registrado. Ahora crea su primera convocatoria."])

    # --- Asignaciones ---------------------------------------------------------------------------------

    @router.get("/asignaciones")
    def asignaciones(request: Request, actor: Actor) -> HTMLResponse:
        lista, responsables = programas.responsables(actor)
        return vistas.pagina(request, "convocatorias/asignaciones.html",
                             {"lista": lista, "responsables": responsables})

    @router.post("/asignaciones/{programa_id}", dependencies=csrf)
    def asignar(actor: Actor, programa_id: Id, usuario: Campo = "") -> Response:
        try:
            usuario_id = entero(usuario, "Responsable")
            if usuario_id is None:
                raise ReglaIncumplida("Elige un responsable académico.")
            programas.asignar(actor, programa_id, usuario_id)
        except ReglaIncumplida as error:
            return vistas.redirigir("/panel/asignaciones", [error.mensaje], tipo="danger")
        return vistas.redirigir("/panel/asignaciones", ["Asignación guardada."])

    @router.post("/asignaciones/{programa_id}/quitar/{usuario_id}", dependencies=csrf)
    def quitar(actor: Actor, programa_id: Id, usuario_id: Id) -> Response:
        programas.quitar(actor, programa_id, usuario_id)
        return vistas.redirigir("/panel/asignaciones", ["Se quitó la asignación."])

    return router
