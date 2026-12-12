"""Archivos y enlaces: el material de cada convocatoria y su grupo de WhatsApp, los
archivos institucionales (guía de titulación y plantillas), el QR de pago y los enlaces
institucionales (formulario de inscripción y normas).

Igual que las demás rutas del panel: traducen el formulario y llaman al caso de uso. Las
subidas llegan como multipart/form-data; se lee como máximo el tamaño permitido más un
byte, y el dominio decide (por el contenido, no por la extensión) si el archivo sirve.
"""

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Path, Request, UploadFile
from fastapi.responses import HTMLResponse, Response

from app.adaptadores.entrada.panel.sesion import Autenticacion
from app.adaptadores.entrada.panel.vistas import Vistas
from app.aplicacion.panel.archivos import ArchivoSubido, ServiciosArchivos, ServiciosQrPago
from app.aplicacion.panel.enlaces import ServiciosEnlaces
from app.aplicacion.panel.puertos import ArchivoGuardado
from app.dominio.archivos import (
    ENLACES_INSTITUCIONALES,
    NOMBRES_ENLACE,
    NOMBRES_FORMATO,
    TIPOS,
    TIPOS_DE_CONVOCATORIA,
    TIPOS_INSTITUCIONALES,
    mostrar_tamano,
)
from app.dominio.convocatorias import NOMBRES_ESTADO
from app.dominio.errores import ReglaIncumplida
from app.dominio.seguridad import Usuario

Campo = Annotated[str, Form()]
Id = Annotated[int, Path(gt=0, lt=2**63)]
# Opcional: si la persona no elige archivo, el dominio responde «Elige un archivo».
Subida = Annotated[UploadFile | None, File()]


def leer_subida(archivo: UploadFile | None, titulo: str, tamano_maximo: int) -> ArchivoSubido:
    """Nunca se lee más de lo permitido: un byte de más basta para rechazarlo."""
    if archivo is None:
        return ArchivoSubido(titulo, None, b"")
    return ArchivoSubido(titulo, archivo.filename, archivo.file.read(tamano_maximo + 1))


def volver_a(archivo: ArchivoGuardado) -> str:
    """La página donde se gestiona el archivo."""
    if archivo.convocatoria_id:
        return f"/panel/convocatorias/{archivo.convocatoria_id}/archivos"
    return "/panel/medios-pago" if archivo.tipo == "qr_pago" else "/panel/archivos"


def ayuda_formatos(tipos: tuple[str, ...]) -> list[tuple[str, str]]:
    """«Brochure: PDF, PNG o JPEG», para que la persona sepa qué puede subir."""
    return [(TIPOS[t].nombre, ", ".join(NOMBRES_FORMATO[f] for f in TIPOS[t].formatos)) for t in tipos]


def crear_router_archivos(vistas: Vistas, archivos: ServiciosArchivos, qr: ServiciosQrPago,
                          enlaces: ServiciosEnlaces, autenticacion: Autenticacion) -> APIRouter:
    router = APIRouter(prefix="/panel", include_in_schema=False)
    csrf = [Depends(vistas.csrf.exigir)]
    Actor = Annotated[Usuario, Depends(autenticacion.usuario)]
    maximo = archivos.tamano_maximo
    comunes = {"tipos": TIPOS, "mostrar_tamano": mostrar_tamano, "tamano_maximo": mostrar_tamano(maximo)}

    def errores(error: str | None) -> dict:
        return {"mensajes": [{"tipo": "danger", "texto": error}] if error else []}

    # --- Archivos y grupo de WhatsApp de una convocatoria ---------------------------------------------

    def pagina_convocatoria(request: Request, actor: Usuario, convocatoria_id: int, texto: dict | None = None,
                            error: str | None = None) -> HTMLResponse:
        pagina = archivos.de_convocatoria(actor, convocatoria_id)
        return vistas.pagina(request, "archivos/convocatoria.html", {
            **comunes, "p": pagina, "c": pagina.convocatoria, "estados": NOMBRES_ESTADO,
            "opciones_tipo": [(t, TIPOS[t].nombre) for t in TIPOS_DE_CONVOCATORIA],
            "formatos": ayuda_formatos(TIPOS_DE_CONVOCATORIA),
            "texto": texto or {"tipo": "brochure", "titulo": "",
                               "url": pagina.grupo.url if pagina.grupo else ""},
            **errores(error),
        }, estado=422 if error else 200)

    @router.get("/convocatorias/{convocatoria_id}/archivos")
    def ver_archivos_convocatoria(request: Request, actor: Actor, convocatoria_id: Id) -> HTMLResponse:
        return pagina_convocatoria(request, actor, convocatoria_id)

    @router.post("/convocatorias/{convocatoria_id}/archivos", dependencies=csrf)
    def subir_a_convocatoria(request: Request, actor: Actor, convocatoria_id: Id, archivo: Subida = None,
                             tipo: Campo = "", titulo: Campo = "") -> Response:
        try:
            archivos.subir_a_convocatoria(actor, convocatoria_id, tipo, leer_subida(archivo, titulo, maximo))
        except ReglaIncumplida as error:
            return pagina_convocatoria(request, actor, convocatoria_id, {"tipo": tipo, "titulo": titulo, "url": ""},
                                       error.mensaje)
        aviso = "Archivo publicado. El chat ya lo envía a quien lo pida."
        if TIPOS.get(tipo) and TIPOS[tipo].unico:  # type: ignore[call-overload]
            aviso += f" Si había otro {TIPOS[tipo].nombre.lower()}, quedó retirado."  # type: ignore[index]
        return vistas.redirigir(f"/panel/convocatorias/{convocatoria_id}/archivos", [aviso])

    @router.post("/convocatorias/{convocatoria_id}/grupo", dependencies=csrf)
    def guardar_grupo(request: Request, actor: Actor, convocatoria_id: Id, url: Campo = "") -> Response:
        try:
            cambiado = enlaces.guardar_grupo(actor, convocatoria_id, url)
        except ReglaIncumplida as error:
            return pagina_convocatoria(request, actor, convocatoria_id, {"tipo": "brochure", "titulo": "", "url": url},
                                       error.mensaje)
        return vistas.redirigir(f"/panel/convocatorias/{convocatoria_id}/archivos", [
            "Enlace del grupo guardado. Se enviará a los inscritos que acepten recibirlo." if cambiado
            else "El grupo ya tenía ese enlace: no hubo cambios."])

    @router.post("/convocatorias/{convocatoria_id}/grupo/retirar", dependencies=csrf)
    def retirar_grupo(actor: Actor, convocatoria_id: Id) -> Response:
        url = f"/panel/convocatorias/{convocatoria_id}/archivos"
        try:
            enlaces.retirar_grupo(actor, convocatoria_id)
        except ReglaIncumplida as error:
            return vistas.redirigir(url, [error.mensaje], tipo="danger")
        return vistas.redirigir(url, ["Se retiró el enlace del grupo: ya no se enviará."])

    # --- Archivos institucionales -------------------------------------------------------------------------

    def pagina_institucionales(request: Request, actor: Usuario, texto: dict | None = None,
                               error: str | None = None) -> HTMLResponse:
        return vistas.pagina(request, "archivos/institucionales.html", {
            **comunes, "p": archivos.institucionales(actor),
            "opciones_tipo": [(t, TIPOS[t].nombre) for t in TIPOS_INSTITUCIONALES],
            "formatos": ayuda_formatos(TIPOS_INSTITUCIONALES),
            "texto": texto or {"tipo": "guia_titulacion", "titulo": ""}, **errores(error),
        }, estado=422 if error else 200)

    @router.get("/archivos")
    def ver_institucionales(request: Request, actor: Actor) -> HTMLResponse:
        return pagina_institucionales(request, actor)

    @router.post("/archivos", dependencies=csrf)
    def subir_institucional(request: Request, actor: Actor, archivo: Subida = None, tipo: Campo = "",
                            titulo: Campo = "") -> Response:
        try:
            archivos.subir_institucional(actor, tipo, leer_subida(archivo, titulo, maximo))
        except ReglaIncumplida as error:
            return pagina_institucionales(request, actor, {"tipo": tipo, "titulo": titulo}, error.mensaje)
        aviso = ("Guía publicada: el chat ya la envía a quien pregunta por la titulación; la anterior quedó retirada."
                 if tipo == "guia_titulacion" else
                 "Plantilla publicada. Para que el chat la envíe, lígala a un requisito en «Inscripción».")
        return vistas.redirigir("/panel/archivos", [aviso])

    # --- Cualquier archivo: ver, reemplazar, retirar ----------------------------------------------------------

    @router.get("/archivos/{archivo_id}")
    def ver_archivo(actor: Actor, archivo_id: Id) -> Response:
        archivo, contenido = archivos.ver(actor, archivo_id)
        # El nombre puede tener tildes o espacios: se envía codificado (RFC 6266). Se sirve con
        # su tipo real y, por la cabecera nosniff del panel, el navegador no adivina otro.
        return Response(contenido, media_type=archivo.tipo_mime, headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(archivo.nombre_archivo)}"})

    @router.post("/archivos/{archivo_id}/reemplazar", dependencies=csrf)
    def reemplazar(actor: Actor, archivo_id: Id, archivo: Subida = None, titulo: Campo = "") -> Response:
        try:
            anterior = archivos.reemplazar(actor, archivo_id, leer_subida(archivo, titulo, maximo))
        except ReglaIncumplida as error:
            return vistas.redirigir(volver_a(archivos.archivo(actor, archivo_id)), [error.mensaje], tipo="danger")
        return vistas.redirigir(volver_a(anterior), [
            f"Se reemplazó «{anterior.titulo}». El chat ya envía el archivo nuevo; el anterior quedó retirado."])

    @router.post("/archivos/{archivo_id}/retirar", dependencies=csrf)
    def retirar(actor: Actor, archivo_id: Id) -> Response:
        try:
            archivo, requisitos = archivos.retirar(actor, archivo_id)
        except ReglaIncumplida as error:
            return vistas.redirigir(volver_a(archivos.archivo(actor, archivo_id)), [error.mensaje], tipo="danger")
        aviso = f"Se retiró «{archivo.titulo}»: el chat ya no lo envía. El archivo se conserva en el servidor."
        if requisitos:
            aviso += f" Dejó de adjuntarse con: {', '.join(requisitos)}."
        return vistas.redirigir(volver_a(archivo), [aviso])

    # --- QR de pago -----------------------------------------------------------------------------------

    @router.post("/medios-pago/qr", dependencies=csrf)
    def registrar_qr(actor: Actor, archivo: Subida = None, titulo: Campo = "") -> Response:
        try:
            qr.registrar(actor, leer_subida(archivo, titulo, maximo))
        except ReglaIncumplida as error:
            return vistas.redirigir("/panel/medios-pago", [error.mensaje], tipo="danger")
        return vistas.redirigir("/panel/medios-pago", ["QR registrado y habilitado: el chat ya lo envía "
                                                       "a quien pregunta cómo pagar."])

    @router.post("/medios-pago/{medio_id}/qr/eliminar", dependencies=csrf)
    def eliminar_qr(actor: Actor, medio_id: Id) -> Response:
        try:
            qr.eliminar(actor, medio_id)
        except ReglaIncumplida as error:
            return vistas.redirigir("/panel/medios-pago", [error.mensaje], tipo="danger")
        return vistas.redirigir("/panel/medios-pago", ["Se eliminó el QR: el chat ya no lo envía. "
                                                       "Su imagen se conserva como archivo retirado."])

    # --- Enlaces institucionales ------------------------------------------------------------------------

    def pagina_enlaces(request: Request, actor: Usuario, texto: dict | None = None,
                       error: str | None = None) -> HTMLResponse:
        vigentes = enlaces.institucionales(actor)
        return vistas.pagina(request, "archivos/enlaces.html", {
            "vigentes": vigentes, "nombres": NOMBRES_ENLACE, "tipos": ENLACES_INSTITUCIONALES,
            "texto": texto or {t: (e.url if e else "") for t, e in vigentes.items()}, **errores(error),
        }, estado=422 if error else 200)

    @router.get("/enlaces")
    def ver_enlaces(request: Request, actor: Actor) -> HTMLResponse:
        return pagina_enlaces(request, actor)

    @router.post("/enlaces/{tipo}", dependencies=csrf)
    def guardar_enlace(request: Request, actor: Actor, tipo: str, url: Campo = "") -> Response:
        try:
            cambiado = enlaces.guardar_institucional(actor, tipo, url)
        except ReglaIncumplida as error:
            texto = {t: (e.url if e else "") for t, e in enlaces.institucionales(actor).items()}
            return pagina_enlaces(request, actor, {**texto, tipo: url}, error.mensaje)
        return vistas.redirigir("/panel/enlaces", [
            f"Enlace guardado. El chat ya publica el nuevo «{NOMBRES_ENLACE[tipo]}»." if cambiado  # type: ignore[index]
            else "El enlace ya era ese: no hubo cambios."])

    @router.post("/enlaces/{tipo}/retirar", dependencies=csrf)
    def retirar_enlace(actor: Actor, tipo: str) -> Response:
        try:
            enlaces.retirar_institucional(actor, tipo)
        except ReglaIncumplida as error:
            return vistas.redirigir("/panel/enlaces", [error.mensaje], tipo="danger")
        return vistas.redirigir("/panel/enlaces", ["Se retiró el enlace: el chat ya no lo ofrece."])

    return router
