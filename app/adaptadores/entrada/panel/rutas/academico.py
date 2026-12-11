"""Información académica: contenido de cada convocatoria (módulos) y docentes.

Igual que las demás rutas del panel: leen el formulario como texto, lo convierten a
los tipos del dominio y llaman al caso de uso.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Path, Request
from fastapi.responses import HTMLResponse, Response

from app.adaptadores.entrada.panel.rutas.convocatorias import entero
from app.adaptadores.entrada.panel.sesion import Autenticacion
from app.adaptadores.entrada.panel.vistas import Vistas
from app.aplicacion.panel.academico import ServiciosAcademicos, ServiciosDocentes
from app.aplicacion.panel.puertos import Docente, Modulo
from app.dominio.convocatorias import NOMBRES_ESTADO
from app.dominio.docencia import DatosDocente, DatosModulo
from app.dominio.errores import ReglaIncumplida
from app.dominio.seguridad import Usuario

Campo = Annotated[str, Form()]
Marcados = Annotated[list[str], Form()]
Id = Annotated[int, Path(gt=0, lt=2**63)]


def datos_modulo(nombre: str, tipo: str, descripcion: str, docentes: list[str]) -> DatosModulo:
    ids = tuple(n for n in (entero(d, "Docente") for d in docentes) if n is not None)
    return DatosModulo(nombre, entero(tipo, "Tipo de contenido"), descripcion, ids)


def texto_modulo(modulo: Modulo | None) -> dict:
    if modulo is None:
        return {"nombre": "", "tipo": "", "descripcion": "", "docentes": []}
    d = modulo.datos
    return {"nombre": d.nombre or "", "tipo": d.tipo_id or "", "descripcion": d.descripcion or "",
            "docentes": [str(i) for i in d.docentes]}


def texto_docente(docente: Docente | None) -> dict[str, str]:
    if docente is None:
        return {"nombre_completo": "", "grado_academico": "", "telefono": ""}
    d = docente.datos
    return {"nombre_completo": d.nombre_completo or "", "grado_academico": d.grado_academico or "",
            "telefono": d.telefono or ""}


def crear_router_academico(vistas: Vistas, academicos: ServiciosAcademicos, docentes: ServiciosDocentes,
                           autenticacion: Autenticacion) -> APIRouter:
    router = APIRouter(prefix="/panel", include_in_schema=False)
    csrf = [Depends(vistas.csrf.exigir)]
    Actor = Annotated[Usuario, Depends(autenticacion.usuario)]

    def errores(error: str | None) -> dict:
        return {"mensajes": [{"tipo": "danger", "texto": error}] if error else []}

    # --- Contenido académico de una convocatoria -------------------------------------------------

    def pagina_contenido(request: Request, actor: Actor, convocatoria_id: int, texto: dict | None = None,
                         error: str | None = None) -> HTMLResponse:
        contenido = academicos.contenido(actor, convocatoria_id)
        return vistas.pagina(request, "academico/contenido.html", {
            "contenido": contenido, "c": contenido.convocatoria, "estados": NOMBRES_ESTADO,
            "texto": texto or texto_modulo(None), **errores(error),
        }, estado=422 if error else 200)

    @router.get("/convocatorias/{convocatoria_id}/contenido")
    def contenido(request: Request, actor: Actor, convocatoria_id: Id) -> HTMLResponse:
        return pagina_contenido(request, actor, convocatoria_id)

    @router.post("/convocatorias/{convocatoria_id}/contenido", dependencies=csrf)
    def agregar(request: Request, actor: Actor, convocatoria_id: Id, nombre: Campo = "", tipo: Campo = "",
                descripcion: Campo = "", docentes: Marcados = []) -> Response:  # noqa: B006
        texto = {"nombre": nombre, "tipo": tipo, "descripcion": descripcion, "docentes": docentes}
        try:
            modulo_id = academicos.agregar(actor, convocatoria_id, datos_modulo(nombre, tipo, descripcion, docentes))
        except ReglaIncumplida as error:
            return pagina_contenido(request, actor, convocatoria_id, texto, error.mensaje)
        return vistas.redirigir(f"/panel/convocatorias/{convocatoria_id}/contenido#modulo-{modulo_id}",
                                [f"Se agregó «{nombre.strip()}» al final del contenido."])

    def pagina_modulo(request: Request, actor: Actor, modulo_id: int, texto: dict | None = None,
                      error: str | None = None) -> HTMLResponse:
        contenido, modulo = academicos.modulo(actor, modulo_id)
        return vistas.pagina(request, "academico/modulo.html", {
            "contenido": contenido, "c": contenido.convocatoria, "modulo": modulo,
            "texto": texto or texto_modulo(modulo), **errores(error),
        }, estado=422 if error else 200)

    @router.get("/modulos/{modulo_id}")
    def ver_modulo(request: Request, actor: Actor, modulo_id: Id) -> HTMLResponse:
        return pagina_modulo(request, actor, modulo_id)

    @router.post("/modulos/{modulo_id}", dependencies=csrf)
    def editar_modulo(request: Request, actor: Actor, modulo_id: Id, nombre: Campo = "", tipo: Campo = "",
                      descripcion: Campo = "", docentes: Marcados = []) -> Response:  # noqa: B006
        texto = {"nombre": nombre, "tipo": tipo, "descripcion": descripcion, "docentes": docentes}
        try:
            convocatoria_id = academicos.editar(actor, modulo_id, datos_modulo(nombre, tipo, descripcion, docentes))
        except ReglaIncumplida as error:
            return pagina_modulo(request, actor, modulo_id, texto, error.mensaje)
        return vistas.redirigir(f"/panel/convocatorias/{convocatoria_id}/contenido#modulo-{modulo_id}",
                                ["Cambios guardados. El chat ya responde con el texto nuevo."])

    @router.post("/modulos/{modulo_id}/subir", dependencies=csrf)
    def subir(actor: Actor, modulo_id: Id) -> Response:
        convocatoria_id = academicos.mover(actor, modulo_id, "subir")
        return vistas.redirigir(f"/panel/convocatorias/{convocatoria_id}/contenido#modulo-{modulo_id}", [])

    @router.post("/modulos/{modulo_id}/bajar", dependencies=csrf)
    def bajar(actor: Actor, modulo_id: Id) -> Response:
        convocatoria_id = academicos.mover(actor, modulo_id, "bajar")
        return vistas.redirigir(f"/panel/convocatorias/{convocatoria_id}/contenido#modulo-{modulo_id}", [])

    @router.post("/modulos/{modulo_id}/eliminar", dependencies=csrf)
    def eliminar_modulo(actor: Actor, modulo_id: Id) -> Response:
        try:
            convocatoria_id, nombre = academicos.eliminar(actor, modulo_id)
        except ReglaIncumplida as error:
            contenido_modulo, _ = academicos.modulo(actor, modulo_id)
            return vistas.redirigir(f"/panel/convocatorias/{contenido_modulo.convocatoria.id}/contenido",
                                    [error.mensaje], tipo="danger")
        return vistas.redirigir(f"/panel/convocatorias/{convocatoria_id}/contenido", [f"Se eliminó «{nombre}»."])

    # --- Docentes ------------------------------------------------------------------------------------

    @router.get("/docentes")
    def lista_docentes(request: Request, actor: Actor, q: str = "") -> HTMLResponse:
        return vistas.pagina(request, "academico/docentes.html",
                             {"docentes": docentes.listar(actor, q), "busqueda": q[:100]})

    def pagina_docente(request: Request, actor: Actor, docente_id: int | None, texto: dict | None = None,
                       error: str | None = None) -> HTMLResponse:
        docente = docentes.ficha(actor, docente_id) if docente_id else None
        if docente_id is None:
            actor.exigir_permiso("editar_programa")
        return vistas.pagina(request, "academico/docente.html", {
            "docente": docente, "texto": texto or texto_docente(docente), **errores(error),
        }, estado=422 if error else 200)

    @router.get("/docentes/nuevo")
    def nuevo_docente(request: Request, actor: Actor) -> HTMLResponse:
        return pagina_docente(request, actor, None)

    @router.post("/docentes", dependencies=csrf)
    def registrar_docente(request: Request, actor: Actor, nombre_completo: Campo = "", grado_academico: Campo = "",
                          telefono: Campo = "") -> Response:
        texto = {"nombre_completo": nombre_completo, "grado_academico": grado_academico, "telefono": telefono}
        try:
            docentes.registrar(actor, DatosDocente(nombre_completo, grado_academico, telefono))
        except ReglaIncumplida as error:
            return pagina_docente(request, actor, None, texto, error.mensaje)
        return vistas.redirigir("/panel/docentes", [f"Se registró a {' '.join(nombre_completo.split())}. "
                                                    "Ya puedes asignarlo a un módulo."])

    @router.get("/docentes/{docente_id}")
    def ver_docente(request: Request, actor: Actor, docente_id: Id) -> HTMLResponse:
        return pagina_docente(request, actor, docente_id)

    @router.post("/docentes/{docente_id}", dependencies=csrf)
    def editar_docente(request: Request, actor: Actor, docente_id: Id, nombre_completo: Campo = "",
                       grado_academico: Campo = "", telefono: Campo = "") -> Response:
        texto = {"nombre_completo": nombre_completo, "grado_academico": grado_academico, "telefono": telefono}
        try:
            docentes.editar(actor, docente_id, DatosDocente(nombre_completo, grado_academico, telefono))
        except ReglaIncumplida as error:
            return pagina_docente(request, actor, docente_id, texto, error.mensaje)
        return vistas.redirigir(f"/panel/docentes/{docente_id}", ["Cambios guardados."])

    @router.post("/docentes/{docente_id}/eliminar", dependencies=csrf)
    def eliminar_docente(actor: Actor, docente_id: Id) -> Response:
        try:
            nombre = docentes.eliminar(actor, docente_id)
        except ReglaIncumplida as error:
            return vistas.redirigir(f"/panel/docentes/{docente_id}", [error.mensaje], tipo="danger")
        return vistas.redirigir("/panel/docentes", [f"Se eliminó a {nombre}."])

    return router
