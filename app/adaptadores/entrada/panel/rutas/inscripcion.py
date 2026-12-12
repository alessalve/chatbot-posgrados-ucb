"""Inscripción y titulación: pasos y requisitos por tipo de programa, pasos de titulación
por carrera, perfiles de postulante y contactos institucionales.

Igual que las demás rutas del panel: leen el formulario como texto, lo convierten a los
tipos del dominio y llaman al caso de uso. Todo es del coordinador.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Path, Query, Request
from fastapi.responses import HTMLResponse, Response

from app.adaptadores.entrada.panel.rutas.convocatorias import entero
from app.adaptadores.entrada.panel.sesion import Autenticacion
from app.adaptadores.entrada.panel.vistas import Vistas
from app.aplicacion.panel.inscripcion import (
    ServiciosContactos,
    ServiciosInscripcion,
    ServiciosPerfiles,
    ServiciosTitulacion,
)
from app.aplicacion.panel.puertos import PasoGuardado
from app.dominio.errores import ReglaIncumplida
from app.dominio.procedimientos import (
    MARCADORES_INSCRIPCION,
    MARCADORES_TITULACION,
    DatosContacto,
    DatosPaso,
    DatosPerfil,
    DatosRequisito,
)
from app.dominio.seguridad import Usuario

Campo = Annotated[str, Form()]
Id = Annotated[int, Path(gt=0, lt=2**63)]
Opcional = Annotated[int | None, Query(gt=0, lt=2**15)]


def url_inscripcion(tipo_id: int | None) -> str:
    return "/panel/inscripcion" + (f"?tipo={tipo_id}" if tipo_id else "")


def url_titulacion(carrera_id: int) -> str:
    return f"/panel/titulacion?carrera={carrera_id}"


def siguiente_orden(pasos: list[PasoGuardado]) -> str:
    """Para un paso nuevo se sugiere el número siguiente al último."""
    return str(max((p.datos.orden or 0 for p in pasos), default=0) + 1)


# --- Formularios ----------------------------------------------------------------------------------


class FormularioPaso:
    def __init__(self, orden: Campo = "", instruccion: Campo = ""):
        self.texto = {"orden": orden, "instruccion": instruccion}

    def paso(self) -> DatosPaso:
        return DatosPaso(entero(self.texto["orden"], "Número de orden"), self.texto["instruccion"])


class FormularioRequisito:
    def __init__(self, documento: Campo = "", detalle: Campo = "", plazo_entrega: Campo = "",
                 indispensable: Campo = "", plantilla: Campo = ""):
        self.texto = {k: v for k, v in locals().items() if k != "self"}

    def requisito(self) -> DatosRequisito:
        t = self.texto
        return DatosRequisito(t["documento"], t["detalle"], t["plazo_entrega"], t["indispensable"] == "si",
                              entero(t["plantilla"], "Plantilla"))


class FormularioPerfil:
    def __init__(self, nombre: Campo = "", descripcion: Campo = ""):
        self.texto = {"nombre": nombre, "descripcion": descripcion}

    def perfil(self) -> DatosPerfil:
        return DatosPerfil(**self.texto)


class FormularioContacto:
    def __init__(self, tema: Campo = "", nombre: Campo = "", cargo: Campo = "", correo: Campo = "",
                 telefono: Campo = ""):
        self.texto = {k: v for k, v in locals().items() if k != "self"}

    def contacto(self) -> DatosContacto:
        t = self.texto
        return DatosContacto(entero(t["tema"], "Tema"), t["nombre"], t["cargo"], t["correo"], t["telefono"])


def texto_paso(paso: PasoGuardado | None, sugerido: str = "") -> dict[str, str]:
    if paso is None:
        return {"orden": sugerido, "instruccion": ""}
    return {"orden": str(paso.datos.orden or ""), "instruccion": paso.datos.instruccion or ""}


def crear_router_inscripcion(vistas: Vistas, inscripcion: ServiciosInscripcion, titulacion: ServiciosTitulacion,
                             perfiles: ServiciosPerfiles, contactos: ServiciosContactos,
                             autenticacion: Autenticacion) -> APIRouter:
    router = APIRouter(prefix="/panel", include_in_schema=False)
    csrf = [Depends(vistas.csrf.exigir)]
    Actor = Annotated[Usuario, Depends(autenticacion.usuario)]

    def errores(error: str | None) -> dict:
        return {"mensajes": [{"tipo": "danger", "texto": error}] if error else []}

    def pagina_paso(request: Request, contexto: dict, texto: dict, error: str | None) -> HTMLResponse:
        return vistas.pagina(request, "inscripcion/paso.html", {**contexto, "texto": texto, **errores(error)},
                             estado=422 if error else 200)

    # --- Pasos y requisitos de inscripción -------------------------------------------------------------

    @router.get("/inscripcion")
    def ver_inscripcion(request: Request, actor: Actor, tipo: Opcional = None) -> HTMLResponse:
        return vistas.pagina(request, "inscripcion/inscripcion.html",
                             {"p": inscripcion.pagina(actor, tipo), "marcadores": MARCADORES_INSCRIPCION})

    def contexto_paso_inscripcion(actor: Usuario, paso: PasoGuardado | None, tipo_id: int | None) -> dict:
        alcance = inscripcion.nombre_alcance(actor, tipo_id)
        return {"paso": paso, "seccion": "Pasos de inscripción", "alcance": alcance,
                "volver": url_inscripcion(tipo_id), "marcadores": MARCADORES_INSCRIPCION,
                "accion": f"/panel/inscripcion/pasos/{paso.id}" if paso else "/panel/inscripcion/pasos",
                "oculto": ("tipo", tipo_id or ""), "intercalado": True}

    @router.get("/inscripcion/pasos/nuevo")
    def nuevo_paso(request: Request, actor: Actor, tipo: Opcional = None) -> HTMLResponse:
        sugerido = siguiente_orden(inscripcion.pagina(actor, tipo).pasos)
        return pagina_paso(request, contexto_paso_inscripcion(actor, None, tipo), texto_paso(None, sugerido), None)

    @router.post("/inscripcion/pasos", dependencies=csrf)
    def agregar_paso(request: Request, actor: Actor, formulario: Annotated[FormularioPaso, Depends()],
                     tipo: Campo = "") -> Response:
        tipo_id = entero(tipo, "Tipo de programa")
        try:
            inscripcion.agregar_paso(actor, tipo_id, formulario.paso())
        except ReglaIncumplida as error:
            return pagina_paso(request, contexto_paso_inscripcion(actor, None, tipo_id), formulario.texto,
                               error.mensaje)
        return vistas.redirigir(url_inscripcion(tipo_id), ["Paso agregado. El chat ya lo publica."])

    @router.get("/inscripcion/pasos/{paso_id}")
    def ver_paso(request: Request, actor: Actor, paso_id: Id) -> HTMLResponse:
        paso, _ = inscripcion.paso(actor, paso_id)
        return pagina_paso(request, contexto_paso_inscripcion(actor, paso, paso.alcance), texto_paso(paso), None)

    @router.post("/inscripcion/pasos/{paso_id}", dependencies=csrf)
    def editar_paso(request: Request, actor: Actor, paso_id: Id,
                    formulario: Annotated[FormularioPaso, Depends()]) -> Response:
        try:
            tipo_id = inscripcion.editar_paso(actor, paso_id, formulario.paso())
        except ReglaIncumplida as error:
            paso, _ = inscripcion.paso(actor, paso_id)
            return pagina_paso(request, contexto_paso_inscripcion(actor, paso, paso.alcance), formulario.texto,
                               error.mensaje)
        return vistas.redirigir(url_inscripcion(tipo_id), ["Cambios guardados."])

    @router.post("/inscripcion/pasos/{paso_id}/eliminar", dependencies=csrf)
    def eliminar_paso(actor: Actor, paso_id: Id) -> Response:
        tipo_id = inscripcion.eliminar_paso(actor, paso_id)
        return vistas.redirigir(url_inscripcion(tipo_id), ["Se eliminó el paso."])

    def pagina_requisito(request: Request, actor: Usuario, requisito_id: int | None, tipo_id: int | None,
                         texto: dict | None = None, error: str | None = None) -> HTMLResponse:
        requisito, alcance = inscripcion.requisito(actor, requisito_id) if requisito_id else \
            (None, inscripcion.nombre_alcance(actor, tipo_id))
        datos = requisito.datos if requisito else DatosRequisito("")
        # Las plantillas vigentes; si la que tenía se retiró, sigue en la lista para no perderla al guardar.
        plantillas = inscripcion.plantillas(actor)
        if datos.archivo_id and datos.archivo_id not in dict(plantillas):
            plantillas.append((datos.archivo_id, "Plantilla retirada (el chat ya no la envía)"))
        return vistas.pagina(request, "inscripcion/requisito.html", {
            "requisito": requisito, "alcance": alcance, "tipo_id": tipo_id or "", "plantillas": plantillas,
            "volver": url_inscripcion(requisito.tipo_programa_id if requisito else tipo_id),
            "texto": texto or {"documento": datos.documento or "", "detalle": datos.detalle or "",
                               "plazo_entrega": datos.plazo_entrega or "",
                               "indispensable": "si" if datos.indispensable else "",
                               "plantilla": str(datos.archivo_id or "")},
            **errores(error),
        }, estado=422 if error else 200)

    @router.get("/inscripcion/requisitos/nuevo")
    def nuevo_requisito(request: Request, actor: Actor, tipo: Opcional = None) -> HTMLResponse:
        return pagina_requisito(request, actor, None, tipo)

    @router.post("/inscripcion/requisitos", dependencies=csrf)
    def agregar_requisito(request: Request, actor: Actor, formulario: Annotated[FormularioRequisito, Depends()],
                          tipo: Campo = "") -> Response:
        tipo_id = entero(tipo, "Tipo de programa")
        try:
            inscripcion.agregar_requisito(actor, tipo_id, formulario.requisito())
        except ReglaIncumplida as error:
            return pagina_requisito(request, actor, None, tipo_id, formulario.texto, error.mensaje)
        return vistas.redirigir(url_inscripcion(tipo_id), ["Requisito agregado. El chat ya lo publica."])

    @router.get("/inscripcion/requisitos/{requisito_id}")
    def ver_requisito(request: Request, actor: Actor, requisito_id: Id) -> HTMLResponse:
        return pagina_requisito(request, actor, requisito_id, None)

    @router.post("/inscripcion/requisitos/{requisito_id}", dependencies=csrf)
    def editar_requisito(request: Request, actor: Actor, requisito_id: Id,
                         formulario: Annotated[FormularioRequisito, Depends()]) -> Response:
        try:
            tipo_id = inscripcion.editar_requisito(actor, requisito_id, formulario.requisito())
        except ReglaIncumplida as error:
            return pagina_requisito(request, actor, requisito_id, None, formulario.texto, error.mensaje)
        return vistas.redirigir(url_inscripcion(tipo_id), ["Cambios guardados."])

    @router.post("/inscripcion/requisitos/{requisito_id}/eliminar", dependencies=csrf)
    def eliminar_requisito(actor: Actor, requisito_id: Id) -> Response:
        tipo_id = inscripcion.eliminar_requisito(actor, requisito_id)
        return vistas.redirigir(url_inscripcion(tipo_id), ["Se eliminó el requisito."])

    # --- Pasos de titulación vía diplomado ------------------------------------------------------------

    @router.get("/titulacion")
    def ver_titulacion(request: Request, actor: Actor, carrera: Opcional = None) -> HTMLResponse:
        return vistas.pagina(request, "inscripcion/titulacion.html",
                             {"p": titulacion.pagina(actor, carrera), "marcadores": MARCADORES_TITULACION})

    def contexto_paso_titulacion(actor: Usuario, paso: PasoGuardado | None, carrera_id: int) -> dict:
        return {"paso": paso, "seccion": "Pasos de titulación vía diplomado",
                "alcance": titulacion.nombre_carrera(actor, carrera_id), "volver": url_titulacion(carrera_id),
                "marcadores": MARCADORES_TITULACION,
                "accion": f"/panel/titulacion/pasos/{paso.id}" if paso else "/panel/titulacion/pasos",
                "oculto": ("carrera", carrera_id), "intercalado": True}

    @router.get("/titulacion/pasos/nuevo")
    def nuevo_paso_titulacion(request: Request, actor: Actor, carrera: Annotated[int, Query(gt=0, lt=2**63)]
                              ) -> HTMLResponse:
        sugerido = siguiente_orden(titulacion.pagina(actor, carrera).pasos)
        return pagina_paso(request, contexto_paso_titulacion(actor, None, carrera), texto_paso(None, sugerido), None)

    @router.post("/titulacion/pasos", dependencies=csrf)
    def agregar_paso_titulacion(request: Request, actor: Actor, formulario: Annotated[FormularioPaso, Depends()],
                                carrera: Campo = "") -> Response:
        carrera_id = entero(carrera, "Carrera") or 0
        try:
            titulacion.agregar(actor, carrera_id, formulario.paso())
        except ReglaIncumplida as error:
            return pagina_paso(request, contexto_paso_titulacion(actor, None, carrera_id), formulario.texto,
                               error.mensaje)
        return vistas.redirigir(url_titulacion(carrera_id), ["Paso agregado. El chat ya lo publica."])

    @router.get("/titulacion/pasos/{paso_id}")
    def ver_paso_titulacion(request: Request, actor: Actor, paso_id: Id) -> HTMLResponse:
        paso, _ = titulacion.paso(actor, paso_id)
        return pagina_paso(request, contexto_paso_titulacion(actor, paso, paso.alcance or 0), texto_paso(paso), None)

    @router.post("/titulacion/pasos/{paso_id}", dependencies=csrf)
    def editar_paso_titulacion(request: Request, actor: Actor, paso_id: Id,
                               formulario: Annotated[FormularioPaso, Depends()]) -> Response:
        try:
            carrera_id = titulacion.editar(actor, paso_id, formulario.paso())
        except ReglaIncumplida as error:
            paso, _ = titulacion.paso(actor, paso_id)
            return pagina_paso(request, contexto_paso_titulacion(actor, paso, paso.alcance or 0), formulario.texto,
                               error.mensaje)
        return vistas.redirigir(url_titulacion(carrera_id), ["Cambios guardados."])

    @router.post("/titulacion/pasos/{paso_id}/eliminar", dependencies=csrf)
    def eliminar_paso_titulacion(actor: Actor, paso_id: Id) -> Response:
        carrera_id = titulacion.eliminar(actor, paso_id)
        return vistas.redirigir(url_titulacion(carrera_id), ["Se eliminó el paso."])

    # --- Perfiles de postulante ------------------------------------------------------------------------

    @router.get("/perfiles")
    def lista_perfiles(request: Request, actor: Actor) -> HTMLResponse:
        return vistas.pagina(request, "inscripcion/perfiles.html", {"perfiles": perfiles.listar(actor)})

    def pagina_perfil(request: Request, actor: Usuario, perfil_id: int | None, texto: dict | None = None,
                      error: str | None = None) -> HTMLResponse:
        perfil = perfiles.perfil(actor, perfil_id) if perfil_id else None
        if perfil is None:
            actor.exigir_permiso("gestionar_configuracion")
        return vistas.pagina(request, "inscripcion/perfil.html", {
            "perfil": perfil, **errores(error),
            "texto": texto or {"nombre": perfil.datos.nombre or "", "descripcion": perfil.datos.descripcion or ""}
            if perfil else {"nombre": "", "descripcion": ""},
        }, estado=422 if error else 200)

    @router.get("/perfiles/nuevo")
    def nuevo_perfil(request: Request, actor: Actor) -> HTMLResponse:
        return pagina_perfil(request, actor, None)

    @router.post("/perfiles", dependencies=csrf)
    def registrar_perfil(request: Request, actor: Actor, formulario: Annotated[FormularioPerfil, Depends()]) -> Response:
        try:
            perfiles.registrar(actor, formulario.perfil())
        except ReglaIncumplida as error:
            return pagina_perfil(request, actor, None, formulario.texto, error.mensaje)
        return vistas.redirigir("/panel/perfiles", ["Perfil registrado. El chat ya lo ofrece al final de la lista."])

    @router.get("/perfiles/{perfil_id}")
    def ver_perfil(request: Request, actor: Actor, perfil_id: Id) -> HTMLResponse:
        return pagina_perfil(request, actor, perfil_id)

    @router.post("/perfiles/{perfil_id}", dependencies=csrf)
    def editar_perfil(request: Request, actor: Actor, perfil_id: Id,
                      formulario: Annotated[FormularioPerfil, Depends()]) -> Response:
        try:
            perfiles.editar(actor, perfil_id, formulario.perfil())
        except ReglaIncumplida as error:
            return pagina_perfil(request, actor, perfil_id, formulario.texto, error.mensaje)
        return vistas.redirigir("/panel/perfiles", ["Cambios guardados."])

    @router.post("/perfiles/{perfil_id}/subir", dependencies=csrf)
    def subir_perfil(actor: Actor, perfil_id: Id) -> Response:
        perfiles.mover(actor, perfil_id, "subir")
        return vistas.redirigir("/panel/perfiles", [])

    @router.post("/perfiles/{perfil_id}/bajar", dependencies=csrf)
    def bajar_perfil(actor: Actor, perfil_id: Id) -> Response:
        perfiles.mover(actor, perfil_id, "bajar")
        return vistas.redirigir("/panel/perfiles", [])

    @router.post("/perfiles/{perfil_id}/activar", dependencies=csrf)
    def activar_perfil(actor: Actor, perfil_id: Id, activo: Campo = "") -> Response:
        activar = activo == "si"
        try:
            nombre = perfiles.activar(actor, perfil_id, activar)
        except ReglaIncumplida as error:
            return vistas.redirigir("/panel/perfiles", [error.mensaje], tipo="danger")
        return vistas.redirigir("/panel/perfiles", [
            f"«{nombre}» está activo: el chat lo ofrece." if activar
            else f"«{nombre}» está desactivado: el chat ya no lo ofrece, no lo reconoce en los mensajes ni "
                 "informa sus descuentos. Lo ya registrado con él se conserva."])

    # --- Contactos institucionales --------------------------------------------------------------------

    @router.get("/contactos")
    def lista_contactos(request: Request, actor: Actor) -> HTMLResponse:
        lista, temas = contactos.listar(actor)
        return vistas.pagina(request, "inscripcion/contactos.html", {"contactos": lista, "temas": temas})

    def pagina_contacto(request: Request, actor: Usuario, contacto_id: int | None, texto: dict | None = None,
                        error: str | None = None) -> HTMLResponse:
        if contacto_id:
            contacto, temas = contactos.contacto(actor, contacto_id)
        else:
            contacto, (_, temas) = None, contactos.listar(actor)
        d = contacto.datos if contacto else None
        return vistas.pagina(request, "inscripcion/contacto.html", {
            "contacto": contacto, "temas": [(str(i), nombre) for i, nombre in temas], **errores(error),
            "texto": texto or ({"tema": str(d.tipo_id), "nombre": d.nombre or "", "cargo": d.cargo or "",
                                "correo": d.correo or "", "telefono": d.telefono or ""} if d else
                               {"tema": str(temas[0][0]) if temas else "", "nombre": "", "cargo": "", "correo": "",
                                "telefono": ""}),
        }, estado=422 if error else 200)

    @router.get("/contactos/nuevo")
    def nuevo_contacto(request: Request, actor: Actor) -> HTMLResponse:
        return pagina_contacto(request, actor, None)

    @router.post("/contactos", dependencies=csrf)
    def registrar_contacto(request: Request, actor: Actor,
                           formulario: Annotated[FormularioContacto, Depends()]) -> Response:
        try:
            contactos.registrar(actor, formulario.contacto())
        except ReglaIncumplida as error:
            return pagina_contacto(request, actor, None, formulario.texto, error.mensaje)
        return vistas.redirigir("/panel/contactos", ["Contacto registrado."])

    @router.get("/contactos/{contacto_id}")
    def ver_contacto(request: Request, actor: Actor, contacto_id: Id) -> HTMLResponse:
        return pagina_contacto(request, actor, contacto_id)

    @router.post("/contactos/{contacto_id}", dependencies=csrf)
    def editar_contacto(request: Request, actor: Actor, contacto_id: Id,
                        formulario: Annotated[FormularioContacto, Depends()]) -> Response:
        try:
            contactos.editar(actor, contacto_id, formulario.contacto())
        except ReglaIncumplida as error:
            return pagina_contacto(request, actor, contacto_id, formulario.texto, error.mensaje)
        return vistas.redirigir("/panel/contactos", ["Cambios guardados."])

    @router.post("/contactos/{contacto_id}/eliminar", dependencies=csrf)
    def eliminar_contacto(actor: Actor, contacto_id: Id) -> Response:
        nombre = contactos.eliminar(actor, contacto_id)
        return vistas.redirigir("/panel/contactos", [f"Se eliminó el contacto «{nombre}»."])

    return router
