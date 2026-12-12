"""Interesados, inscripciones y planillas (coordinador y responsable académico, cada uno
en su alcance).

Igual que las demás rutas del panel: traducen el formulario y llaman al caso de uso.
Ningún dato personal viaja en la URL: los filtros son ids y estados; el nombre, el
celular y el correo van siempre en el cuerpo de un POST.
"""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Path, Request, UploadFile
from fastapi.responses import HTMLResponse, Response

from app.adaptadores.entrada.panel.rutas.convocatorias import entero, fecha
from app.adaptadores.entrada.panel.sesion import Autenticacion
from app.adaptadores.entrada.panel.vistas import Vistas
from app.aplicacion.panel.interesados import ServiciosInteresados
from app.aplicacion.panel.planillas import NOMBRES_ESTADO, ServiciosPlanillas
from app.aplicacion.panel.puertos import FilaConvocatoria, FiltroSeguimiento
from app.dominio.errores import ConflictoDeRevision, ReglaIncumplida
from app.dominio.interesados import ESTADOS_INTERES, DatosPersona, DatosSeguimiento
from app.dominio.seguridad import Usuario

Campo = Annotated[str, Form()]
Id = Annotated[int, Path(gt=0, lt=2**63)]
Subida = Annotated[UploadFile | None, File()]

ESTADOS_INSCRIPCION = {"sin_confirmar": "Sin confirmar", "confirmada": "Confirmada", "retirada": "Retirada",
                       "no_aplica": "—"}
INTERES_EN = {"actual": "Versión actual", "futura": "Versión futura"}
MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CAMPOS_PERSONA = ("nombres", "apellidos", "telefono", "correo", "pais", "departamento_residencia",
                  "lugar_titulacion")


def _id(valor: str) -> int | None:
    return int(valor) if valor.isdigit() and len(valor) < 10 else None


def leer_filtro(programa: str, convocatoria: str, interes_en: str, estado_interes: str,
                estado_inscripcion: str) -> FiltroSeguimiento:
    """Lo que no se reconoce se ignora: un filtro inválido muestra todo, no un error."""
    return FiltroSeguimiento(
        _id(programa), _id(convocatoria), interes_en if interes_en in INTERES_EN else None,
        estado_interes if estado_interes in ESTADOS_INTERES else None,
        estado_inscripcion if estado_inscripcion in ESTADOS_INSCRIPCION else None)


def nombre_convocatoria(c: FilaConvocatoria) -> str:
    return f"{c.programa} (versión {c.numero_version})"


class FormularioPersona:
    def __init__(self, nombres: Campo = "", apellidos: Campo = "", telefono: Campo = "", correo: Campo = "",
                 pais: Campo = "", departamento_residencia: Campo = "", lugar_titulacion: Campo = ""):
        self.texto = {k: v for k, v in locals().items() if k != "self"}

    def datos(self) -> DatosPersona:
        t = self.texto
        return DatosPersona(t["nombres"], t["telefono"], t["apellidos"], t["correo"], t["pais"],
                            t["departamento_residencia"], t["lugar_titulacion"])


def crear_router_interesados(vistas: Vistas, interesados: ServiciosInteresados, planillas: ServiciosPlanillas,
                             autenticacion: Autenticacion) -> APIRouter:
    router = APIRouter(prefix="/panel", include_in_schema=False)
    csrf = [Depends(vistas.csrf.exigir)]
    Actor = Annotated[Usuario, Depends(autenticacion.usuario)]
    Persona = Annotated[FormularioPersona, Depends()]
    comunes = {"estados_interes": ESTADOS_INTERES, "estados_inscripcion": ESTADOS_INSCRIPCION,
               "interes_en": INTERES_EN, "nombre_convocatoria": nombre_convocatoria}

    def error(texto: str | None) -> list[dict]:
        return [{"tipo": "danger", "texto": texto}] if texto else []

    # --- Listado y planilla --------------------------------------------------------------------

    @router.get("/interesados")
    def lista(request: Request, actor: Actor, programa: str = "", convocatoria: str = "", interes_en: str = "",
              estado_interes: str = "", estado_inscripcion: str = "") -> HTMLResponse:
        filtro = leer_filtro(programa, convocatoria, interes_en, estado_interes, estado_inscripcion)
        listado = interesados.listar(actor, filtro)
        return vistas.pagina(request, "interesados/lista.html", {
            **comunes, "listado": listado, "filtro": filtro,
            "consulta": request.url.query,
            "opciones_programa": [(p.id, p.nombre) for p in listado.programas],
            "opciones_convocatoria": [(c.id, nombre_convocatoria(c)) for c in listado.convocatorias],
        })

    @router.get("/interesados/planilla")
    def descargar(actor: Actor, programa: str = "", convocatoria: str = "", interes_en: str = "",
                  estado_interes: str = "", estado_inscripcion: str = "") -> Response:
        filtro = leer_filtro(programa, convocatoria, interes_en, estado_interes, estado_inscripcion)
        try:
            contenido = planillas.descargar(actor, filtro)
        except ReglaIncumplida as e:
            return vistas.redirigir("/panel/interesados", [e.mensaje], tipo="warning")
        nombre = f"seguimiento_{date.today().strftime('%Y%m%d')}.xlsx"
        return Response(contenido, media_type=MIME_XLSX, headers={
            "Content-Disposition": f'attachment; filename="{nombre}"',
            # Lleva datos personales: que no quede en ninguna caché intermedia.
            "Cache-Control": "no-store",
        })

    # --- Registrar --------------------------------------------------------------------------------

    def pagina_nueva(request: Request, actor: Usuario, texto: dict | None = None,
                     mensaje: str | None = None) -> HTMLResponse:
        convocatorias = interesados.formulario_registro(actor)
        return vistas.pagina(request, "interesados/nueva.html", {
            **comunes, "texto": texto or {"estado": "nuevo"}, "mensajes": error(mensaje),
            "opciones_convocatoria": [(c.id, nombre_convocatoria(c)) for c in convocatorias],
        }, estado=422 if mensaje else 200)

    @router.get("/interesados/nueva")
    def nueva(request: Request, actor: Actor) -> HTMLResponse:
        return pagina_nueva(request, actor)

    @router.post("/interesados", dependencies=csrf)
    def registrar(request: Request, actor: Actor, persona: Persona, convocatoria: Campo = "",
                  estado: Campo = "nuevo", notas: Campo = "") -> Response:
        texto = {**persona.texto, "convocatoria": convocatoria, "estado": estado, "notas": notas}
        try:
            convocatoria_id = _id(convocatoria)
            if convocatoria_id is None:
                raise ReglaIncumplida("Elige la convocatoria que le interesa.")
            nuevo = interesados.registrar(actor, persona.datos(), convocatoria_id, DatosSeguimiento(estado, notas))
        except ReglaIncumplida as e:
            return pagina_nueva(request, actor, texto, e.mensaje)
        return vistas.redirigir(f"/panel/interesados/{nuevo}", ["Persona registrada."])

    # --- Subir planilla -----------------------------------------------------------------------------

    def pagina_planilla(request: Request, actor: Usuario, contexto: dict | None = None,
                        mensaje: str | None = None, estado: int = 200) -> HTMLResponse:
        actor.exigir_permiso("importar_planillas")
        return vistas.pagina(request, "interesados/planilla.html", {
            **(contexto or {}), "nombres_estado": NOMBRES_ESTADO, "mensajes": error(mensaje)}, estado=estado)

    @router.get("/planillas")
    def subir(request: Request, actor: Actor) -> HTMLResponse:
        return pagina_planilla(request, actor)

    @router.post("/planillas", dependencies=csrf)
    def vista_previa(request: Request, actor: Actor, archivo: Subida = None) -> Response:
        contenido = archivo.file.read() if archivo is not None else b""
        try:
            previa = planillas.vista_previa(actor, contenido)
        except ReglaIncumplida as e:
            return pagina_planilla(request, actor, mensaje=e.mensaje, estado=422)
        return pagina_planilla(request, actor, {"previa": previa})

    @router.post("/planillas/confirmar", dependencies=csrf)
    def confirmar(request: Request, actor: Actor, ruta: Campo = "") -> Response:
        try:
            resultado = planillas.confirmar(actor, ruta)
        except ReglaIncumplida as e:
            return pagina_planilla(request, actor, mensaje=e.mensaje, estado=409)
        return pagina_planilla(request, actor, {"aplicada": resultado})

    @router.post("/planillas/descartar", dependencies=csrf)
    def descartar(actor: Actor, ruta: Campo = "") -> Response:
        planillas.descartar(actor, ruta)
        return vistas.redirigir("/panel/planillas", ["Se descartó la planilla: no se aplicó nada."])

    # --- Ficha de la persona ----------------------------------------------------------------------

    def pagina_ficha(request: Request, actor: Usuario, interesado_id: int, texto: dict | None = None,
                     mensaje: str | None = None, estado: int = 200) -> HTMLResponse:
        ficha = interesados.ficha(actor, interesado_id)
        p = ficha.persona.datos
        presentes = {f.convocatoria_id for f in ficha.filas if f.interes_id}
        return vistas.pagina(request, "interesados/ficha.html", {
            **comunes, "f": ficha, "mensajes": error(mensaje), "hoy": date.today().isoformat(),
            "texto": texto or {c: getattr(p, c) or "" for c in CAMPOS_PERSONA},
            "opciones_perfil": [(x.id, x.nombre) for x in ficha.perfiles],
            "opciones_nueva": [(c.id, nombre_convocatoria(c)) for c in ficha.convocatorias
                               if c.id not in presentes],
        }, estado=estado)

    @router.get("/interesados/{interesado_id}")
    def ver(request: Request, actor: Actor, interesado_id: Id) -> HTMLResponse:
        return pagina_ficha(request, actor, interesado_id)

    @router.post("/interesados/{interesado_id}", dependencies=csrf)
    def editar(request: Request, actor: Actor, interesado_id: Id, persona: Persona, revision: Campo = "") -> Response:
        try:
            interesados.editar_persona(actor, interesado_id, entero(revision, "revisión") or 0, persona.datos())
        except ConflictoDeRevision as e:
            return pagina_ficha(request, actor, interesado_id, mensaje=e.mensaje, estado=409)
        except ReglaIncumplida as e:
            return pagina_ficha(request, actor, interesado_id, persona.texto, e.mensaje, 422)
        return vistas.redirigir(f"/panel/interesados/{interesado_id}", ["Datos guardados."])

    @router.post("/interesados/{interesado_id}/intereses", dependencies=csrf)
    def agregar_interes(actor: Actor, interesado_id: Id, convocatoria: Campo = "", estado: Campo = "nuevo",
                        notas: Campo = "") -> Response:
        volver = f"/panel/interesados/{interesado_id}"
        try:
            convocatoria_id = _id(convocatoria)
            if convocatoria_id is None:
                raise ReglaIncumplida("Elige la convocatoria.")
            interesados.agregar_interes(actor, interesado_id, convocatoria_id, DatosSeguimiento(estado, notas))
        except ReglaIncumplida as e:
            return vistas.redirigir(volver, [e.mensaje], tipo="danger")
        return vistas.redirigir(volver, ["Interés registrado."])

    @router.post("/interesados/{interesado_id}/intereses/{interes_id}", dependencies=csrf)
    def seguimiento(actor: Actor, interesado_id: Id, interes_id: Id, estado: Campo = "", notas: Campo = "",
                    revision: Campo = "") -> Response:
        volver = f"/panel/interesados/{interesado_id}"
        try:
            interesados.editar_seguimiento(actor, interesado_id, interes_id, entero(revision, "revisión") or 0,
                                           DatosSeguimiento(estado, notas))
        except ReglaIncumplida as e:
            return vistas.redirigir(volver, [e.mensaje], tipo="danger")
        except ConflictoDeRevision as e:
            return vistas.redirigir(volver, [e.mensaje], tipo="warning")
        return vistas.redirigir(volver, ["Seguimiento guardado."])

    @router.post("/interesados/{interesado_id}/inscripciones/{convocatoria_id}", dependencies=csrf)
    def inscribir(actor: Actor, interesado_id: Id, convocatoria_id: Id, perfil: Campo = "",
                  fecha_inscripcion: Campo = "") -> Response:
        volver = f"/panel/interesados/{interesado_id}"
        try:
            interesados.confirmar_inscripcion(actor, interesado_id, convocatoria_id, _id(perfil),
                                              fecha(fecha_inscripcion, "Fecha de inscripción"))
        except ReglaIncumplida as e:
            return vistas.redirigir(volver, [e.mensaje], tipo="danger")
        return vistas.redirigir(volver, ["Inscripción confirmada."])

    @router.post("/interesados/{interesado_id}/inscripciones/{convocatoria_id}/retirar", dependencies=csrf)
    def retirar(actor: Actor, interesado_id: Id, convocatoria_id: Id) -> Response:
        volver = f"/panel/interesados/{interesado_id}"
        try:
            interesados.retirar_inscripcion(actor, interesado_id, convocatoria_id)
        except ReglaIncumplida as e:
            return vistas.redirigir(volver, [e.mensaje], tipo="danger")
        return vistas.redirigir(volver, ["Inscripción retirada. Queda en su historial."])

    return router
