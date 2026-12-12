"""Casos de uso de archivos, QR de pago y enlaces (etapa 6), con dobles en memoria."""

import pytest

from app.aplicacion.panel.archivos import ArchivoSubido
from app.dominio.errores import NoEncontrado, PermisoDenegado, ReglaIncumplida
from app.dominio.procedimientos import DatosRequisito
from tests.dobles_panel import JPEG, PDF, PNG, TAMANO_MAXIMO_PRUEBAS, crear_panel

CLAVE = "caballo correcto batería grapa"
GRUPO = "https://chat.whatsapp.com/AbCdEfGhIjKlMnOpQrStUv"


def actor(panel, correo):
    return panel.acceso.usuario_de_la_sesion(panel.acceso.ingresar(correo, CLAVE, "10.0.0.1").token)


def subida(titulo: str, contenido: bytes, nombre: str = "archivo.pdf") -> ArchivoSubido:
    return ArchivoSubido(titulo, nombre, contenido)


@pytest.fixture
def panel():
    p = crear_panel()
    b = p.base
    p.coord_id = b.agregar_usuario("Coord", "coord@ucb.edu.bo", "coordinador", contrasena=CLAVE)
    p.ana_id = b.agregar_usuario("Ana", "ana@ucb.edu.bo", "responsable_academico", contrasena=CLAVE)
    b.agregar_usuario("Admin", "admin@ucb.edu.bo", "administrador", contrasena=CLAVE)
    b.estado.departamentos[1]["coordinador"] = p.coord_id
    b.estado.carreras[1]["responsable"] = p.ana_id  # Ana: carrera 1 (programas 10 y 11)
    p.v5 = p.agregar_convocatoria(10, 5, estado="inscripciones_abiertas")
    p.calidad = p.agregar_convocatoria(20, 4, estado="inscripciones_abiertas")  # carrera 2: fuera del alcance de Ana
    p.coord, p.ana, p.admin = (actor(p, c) for c in ("coord@ucb.edu.bo", "ana@ucb.edu.bo", "admin@ucb.edu.bo"))
    return p


def archivos(panel):
    return panel.base.estado.archivos


# --- Archivos de una convocatoria ---------------------------------------------------------------------


def test_la_responsable_sube_el_brochure_de_su_programa(panel):
    archivo_id = panel.archivos.subir_a_convocatoria(panel.ana, panel.v5, "brochure", subida("Brochure V5", PDF))
    guardado = archivos(panel)[archivo_id]
    assert (guardado.convocatoria_id, guardado.tipo, guardado.vigente) == (panel.v5, "brochure", True)
    # El nombre en disco lo genera el sistema, dentro de la carpeta de la convocatoria.
    assert guardado.ruta.startswith(f"convocatorias/{panel.v5}/") and "archivo" not in guardado.ruta
    assert panel.almacen.guardados[guardado.ruta] == PDF
    pagina = panel.archivos.de_convocatoria(panel.ana, panel.v5)
    assert [a.id for a in pagina.vigentes] == [archivo_id] and pagina.retirados == [] and pagina.grupo is None


def test_un_pdf_falso_se_rechaza_y_no_se_escribe_nada(panel):
    with pytest.raises(ReglaIncumplida, match="no es PDF, PNG o JPEG"):
        panel.archivos.subir_a_convocatoria(panel.coord, panel.v5, "brochure",
                                            subida("Brochure", b"<html>no soy un pdf</html>", "brochure.pdf"))
    assert archivos(panel) == {} and panel.almacen.guardados == {}


def test_un_archivo_mas_grande_que_el_maximo_se_rechaza(panel):
    with pytest.raises(ReglaIncumplida, match="pesa más de 64 KB"):
        panel.archivos.subir_a_convocatoria(panel.coord, panel.v5, "brochure",
                                            subida("Brochure", PDF + b"x" * TAMANO_MAXIMO_PRUEBAS))


def test_un_brochure_nuevo_reemplaza_al_vigente(panel):
    primero = panel.archivos.subir_a_convocatoria(panel.coord, panel.v5, "brochure", subida("Brochure 1", PDF))
    segundo = panel.archivos.subir_a_convocatoria(panel.coord, panel.v5, "brochure", subida("Brochure 2", PDF + b"2"))
    assert (archivos(panel)[primero].vigente, archivos(panel)[segundo].vigente) == (False, True)
    # Los documentos informativos pueden ser varios.
    for n in (1, 2):
        panel.archivos.subir_a_convocatoria(panel.coord, panel.v5, "documento_informativo",
                                            subida(f"Doc {n}", PDF + bytes([n]) * 3))
    pagina = panel.archivos.de_convocatoria(panel.coord, panel.v5)
    assert sorted(a.titulo for a in pagina.vigentes) == ["Brochure 2", "Doc 1", "Doc 2"]
    assert [a.titulo for a in pagina.retirados] == ["Brochure 1"]


def test_el_mismo_archivo_no_se_guarda_dos_veces_y_uno_retirado_vuelve(panel):
    primero = panel.archivos.subir_a_convocatoria(panel.coord, panel.v5, "brochure", subida("Brochure 1", PDF))
    with pytest.raises(ReglaIncumplida, match="ya está publicado como «Brochure 1»"):
        panel.archivos.subir_a_convocatoria(panel.coord, panel.v5, "brochure", subida("Otro", PDF))
    with pytest.raises(ReglaIncumplida, match="ya está registrado como «Brochure»"):
        panel.archivos.subir_a_convocatoria(panel.coord, panel.v5, "afiche", subida("Afiche", PDF))
    panel.archivos.subir_a_convocatoria(panel.coord, panel.v5, "brochure", subida("Brochure 2", PDF + b"2"))
    # Volver a subir el primero lo publica de nuevo con el título nuevo, sin copia en disco.
    en_disco = len(panel.almacen.guardados)
    assert panel.archivos.subir_a_convocatoria(panel.coord, panel.v5, "brochure", subida("De vuelta", PDF)) == primero
    assert (archivos(panel)[primero].vigente, archivos(panel)[primero].titulo) == (True, "De vuelta")
    assert len(panel.almacen.guardados) == en_disco


def test_un_tipo_institucional_no_se_sube_a_una_convocatoria(panel):
    with pytest.raises(ReglaIncumplida, match="Elige el tipo"):
        panel.archivos.subir_a_convocatoria(panel.coord, panel.v5, "guia_titulacion", subida("Guía", PDF))


def test_fuera_del_alcance_la_convocatoria_y_sus_archivos_no_existen(panel):
    archivo_id = panel.agregar_archivo("brochure", "Brochure de Calidad", PDF, panel.calidad)
    for operacion in (lambda: panel.archivos.de_convocatoria(panel.ana, panel.calidad),
                      lambda: panel.archivos.subir_a_convocatoria(panel.ana, panel.calidad, "brochure",
                                                                  subida("B", PDF + b"9")),
                      lambda: panel.archivos.ver(panel.ana, archivo_id),
                      lambda: panel.archivos.retirar(panel.ana, archivo_id),
                      lambda: panel.archivos.reemplazar(panel.ana, archivo_id, subida("B", PDF + b"8")),
                      lambda: panel.archivos.ver(panel.coord, 999999)):
        with pytest.raises(NoEncontrado):
            operacion()
    assert archivos(panel)[archivo_id].vigente


def test_el_administrador_no_gestiona_archivos(panel):
    archivo_id = panel.agregar_archivo("brochure", "Brochure", PDF, panel.v5)
    for operacion in (lambda: panel.archivos.de_convocatoria(panel.admin, panel.v5),
                      lambda: panel.archivos.subir_a_convocatoria(panel.admin, panel.v5, "brochure", subida("B", PNG)),
                      lambda: panel.archivos.institucionales(panel.admin),
                      lambda: panel.archivos.ver(panel.admin, archivo_id),
                      lambda: panel.archivos.ver(panel.admin, 999999)):
        with pytest.raises(PermisoDenegado):
            operacion()


# --- Reemplazar y retirar ------------------------------------------------------------------------------


def test_reemplazar_publica_el_nuevo_y_retira_el_anterior(panel):
    anterior = panel.agregar_archivo("afiche", "Afiche", PNG, panel.v5)
    devuelto = panel.archivos.reemplazar(panel.ana, anterior, subida("Afiche nuevo", JPEG, "afiche.jpg"))
    assert devuelto.id == anterior and not archivos(panel)[anterior].vigente
    [nuevo] = [a for a in archivos(panel).values() if a.vigente]
    assert (nuevo.tipo, nuevo.titulo, nuevo.tipo_mime, nuevo.convocatoria_id) == ("afiche", "Afiche nuevo",
                                                                                 "image/jpeg", panel.v5)
    with pytest.raises(ReglaIncumplida, match="ya está retirado"):
        panel.archivos.reemplazar(panel.ana, anterior, subida("Otra vez", PNG + b"1"))


def test_reemplazar_con_otro_formato_del_tipo_se_rechaza_y_no_cambia_nada(panel):
    guia = panel.agregar_archivo("guia_titulacion", "Guía", PDF)
    with pytest.raises(ReglaIncumplida, match="Guía de titulación: solo se admite PDF"):
        panel.archivos.reemplazar(panel.coord, guia, subida("Guía", PNG))
    assert archivos(panel)[guia].vigente


def test_retirar_deja_el_archivo_en_el_almacen(panel):
    archivo_id = panel.agregar_archivo("brochure", "Brochure", PDF, panel.v5)
    ruta = archivos(panel)[archivo_id].ruta
    archivo, requisitos = panel.archivos.retirar(panel.ana, archivo_id)
    assert (archivo.titulo, requisitos, archivos(panel)[archivo_id].vigente) == ("Brochure", [], False)
    assert panel.almacen.guardados[ruta] == PDF  # el físico se conserva
    assert panel.archivos.ver(panel.ana, archivo_id)[1] == PDF  # y se puede revisar desde el panel
    with pytest.raises(ReglaIncumplida, match="ya está retirado"):
        panel.archivos.retirar(panel.ana, archivo_id)


def test_si_la_base_rechaza_la_fila_el_archivo_escrito_se_borra(panel, monkeypatch):
    from tests import dobles_panel

    def rechazar(*_):
        raise ReglaIncumplida("La base rechazó el cambio")

    monkeypatch.setattr(dobles_panel.ArchivosEnMemoria, "crear", rechazar)
    with pytest.raises(ReglaIncumplida, match="La base rechazó"):
        panel.archivos.subir_a_convocatoria(panel.coord, panel.v5, "brochure", subida("Brochure", PDF))
    assert panel.almacen.guardados == {} and len(panel.almacen.descartados) == 1


def test_si_no_se_llega_a_confirmar_el_archivo_escrito_se_borra(panel, monkeypatch):
    from tests import dobles_panel

    def falla_al_confirmar(self):
        raise RuntimeError("se cayó la conexión")

    monkeypatch.setattr(dobles_panel.UnidadEnMemoria, "confirmar", falla_al_confirmar)
    with pytest.raises(RuntimeError):
        panel.archivos.subir_a_convocatoria(panel.coord, panel.v5, "brochure", subida("Brochure", PDF))
    assert panel.almacen.guardados == {} and archivos(panel) == {}


# --- Archivos institucionales -----------------------------------------------------------------------


def test_la_guia_nueva_reemplaza_a_la_vigente_y_solo_la_gestiona_el_coordinador(panel):
    vieja = panel.agregar_archivo("guia_titulacion", "Guía 2025", PDF)
    nueva = panel.archivos.subir_institucional(panel.coord, "guia_titulacion", subida("Guía 2026", PDF + b"26"))
    assert (archivos(panel)[vieja].vigente, archivos(panel)[nueva].vigente) == (False, True)
    assert archivos(panel)[nueva].ruta.startswith("institucionales/guia_titulacion/")
    for operacion in (lambda: panel.archivos.institucionales(panel.ana),
                      lambda: panel.archivos.subir_institucional(panel.ana, "plantilla", subida("P", PDF + b"p")),
                      lambda: panel.archivos.retirar(panel.ana, nueva),
                      lambda: panel.archivos.ver(panel.ana, nueva)):
        with pytest.raises(PermisoDenegado):
            operacion()
    with pytest.raises(ReglaIncumplida, match="Elige el tipo"):
        panel.archivos.subir_institucional(panel.coord, "brochure", subida("B", PDF + b"b"))


def test_la_pagina_institucional_dice_con_que_requisito_va_cada_plantilla(panel):
    plantilla = panel.archivos.subir_institucional(panel.coord, "plantilla", subida("Formulario de titulación", PDF))
    panel.inscripcion.agregar_requisito(panel.coord, None, DatosRequisito("Formulario de titulación vía diplomado",
                                                                          archivo_id=plantilla))
    pagina = panel.archivos.institucionales(panel.coord)
    assert [a.id for a in pagina.vigentes] == [plantilla]
    assert pagina.usos == {plantilla: ["Formulario de titulación vía diplomado"]}


def test_reemplazar_una_plantilla_la_cambia_en_sus_requisitos(panel):
    vieja = panel.agregar_archivo("plantilla", "Formulario 2025", PDF)
    requisito = panel.inscripcion.agregar_requisito(panel.coord, None, DatosRequisito("Formulario", archivo_id=vieja))
    panel.archivos.reemplazar(panel.coord, vieja, subida("Formulario 2026", PDF + b"26"))
    [nueva] = [i for i, a in archivos(panel).items() if a.vigente]
    assert panel.base.estado.requisitos[requisito]["datos"].archivo_id == nueva


def test_retirar_una_plantilla_avisa_con_que_requisitos_iba(panel):
    plantilla = panel.agregar_archivo("plantilla", "Formulario", PDF)
    panel.inscripcion.agregar_requisito(panel.coord, None, DatosRequisito("Formulario", archivo_id=plantilla))
    assert panel.archivos.retirar(panel.coord, plantilla)[1] == ["Formulario"]


def test_un_requisito_solo_se_liga_a_una_plantilla_vigente(panel):
    retirada = panel.agregar_archivo("plantilla", "Vieja", PDF, vigente=False)
    guia = panel.agregar_archivo("guia_titulacion", "Guía", PDF + b"g")
    for archivo_id in (retirada, guia, 999999):
        with pytest.raises(ReglaIncumplida, match="Elige una plantilla vigente"):
            panel.inscripcion.agregar_requisito(panel.coord, None, DatosRequisito("Formulario", archivo_id=archivo_id))
    # Uno que ya la tenía puede guardarse sin perderla, aunque se haya retirado después.
    vigente = panel.agregar_archivo("plantilla", "Formulario", PDF + b"f")
    requisito = panel.inscripcion.agregar_requisito(panel.coord, None, DatosRequisito("Formulario", archivo_id=vigente))
    panel.archivos.retirar(panel.coord, vigente)
    panel.inscripcion.editar_requisito(panel.coord, requisito, DatosRequisito("Formulario firmado", archivo_id=vigente))
    assert panel.inscripcion.plantillas(panel.coord) == []


# --- QR de pago --------------------------------------------------------------------------------------


def test_registrar_un_qr_crea_el_medio_habilitado(panel):
    medio_id = panel.qr_pago.registrar(panel.coord, subida("QR de la Universidad", PNG, "qr.png"))
    medio = panel.base.estado.medios[medio_id]
    archivo = archivos(panel)[medio["archivo_id"]]
    assert (medio["tipo"], medio["habilitado"], archivo.tipo, archivo.convocatoria_id) == ("qr", True, "qr_pago", None)
    assert [m.archivo_id for m in panel.medios_pago.listar(panel.coord)] == [archivo.id]


def test_un_qr_debe_ser_imagen_y_solo_lo_registra_el_coordinador(panel):
    with pytest.raises(ReglaIncumplida, match="QR de pago: solo se admite PNG o JPEG"):
        panel.qr_pago.registrar(panel.coord, subida("QR", PDF))
    with pytest.raises(PermisoDenegado):
        panel.qr_pago.registrar(panel.ana, subida("QR", PNG))
    assert panel.base.estado.medios == {} and archivos(panel) == {}


def test_reemplazar_la_imagen_del_qr_la_cambia_en_su_medio(panel):
    medio_id = panel.agregar_qr(PNG)
    anterior = panel.base.estado.medios[medio_id]["archivo_id"]
    panel.archivos.reemplazar(panel.coord, anterior, subida("QR nuevo", JPEG, "qr.jpg"))
    nuevo = panel.base.estado.medios[medio_id]["archivo_id"]
    assert nuevo != anterior and archivos(panel)[nuevo].vigente and not archivos(panel)[anterior].vigente


def test_el_qr_de_un_medio_no_se_retira_suelto(panel):
    medio_id = panel.agregar_qr(PNG)
    archivo_id = panel.base.estado.medios[medio_id]["archivo_id"]
    with pytest.raises(ReglaIncumplida, match="Este QR es de un medio de pago"):
        panel.archivos.retirar(panel.coord, archivo_id)


def test_eliminar_el_qr_borra_el_medio_y_retira_la_imagen(panel):
    medio_id = panel.agregar_qr(PNG)
    archivo_id = panel.base.estado.medios[medio_id]["archivo_id"]
    panel.qr_pago.eliminar(panel.coord, medio_id)
    assert medio_id not in panel.base.estado.medios and not archivos(panel)[archivo_id].vigente
    cuenta = panel.agregar_cuenta()
    with pytest.raises(ReglaIncumplida, match="es una cuenta bancaria"):
        panel.qr_pago.eliminar(panel.coord, cuenta)
    with pytest.raises(NoEncontrado):
        panel.qr_pago.eliminar(panel.coord, 999999)
    with pytest.raises(PermisoDenegado):
        panel.qr_pago.eliminar(panel.ana, cuenta)


# --- Enlaces ---------------------------------------------------------------------------------------


def enlaces_web(panel):
    return panel.base.estado.enlaces_web


def test_el_grupo_de_whatsapp_es_opcional_y_se_cambia_retirando_el_anterior(panel):
    assert panel.enlaces.guardar_grupo(panel.ana, panel.v5, GRUPO + "?mode=ac_t")
    assert panel.archivos.de_convocatoria(panel.ana, panel.v5).grupo.url == GRUPO
    assert not panel.enlaces.guardar_grupo(panel.ana, panel.v5, GRUPO)  # el mismo: nada que cambiar
    panel.enlaces.guardar_grupo(panel.ana, panel.v5, "https://chat.whatsapp.com/ZyXwVuTsRqPoNmLkJiHgFe")
    assert [(e.url, e.vigente) for e in enlaces_web(panel).values()] == [
        (GRUPO, False), ("https://chat.whatsapp.com/ZyXwVuTsRqPoNmLkJiHgFe", True)]
    panel.enlaces.retirar_grupo(panel.ana, panel.v5)
    assert panel.archivos.de_convocatoria(panel.ana, panel.v5).grupo is None
    with pytest.raises(ReglaIncumplida, match="No hay un enlace vigente"):
        panel.enlaces.retirar_grupo(panel.ana, panel.v5)


def test_abrir_inscripciones_no_exige_el_grupo(panel):
    """Decisión del 12/12/2026: el grupo es opcional (en la etapa 2 se había previsto exigirlo)."""
    ficha = panel.convocatorias.ficha(panel.coord, panel.agregar_convocatoria(10, 6, estado="programada"))
    abrir = next(d for d in ficha.destinos if d.estado == "inscripciones_abiertas")
    assert not any("WhatsApp" in falta for falta in abrir.falta)


def test_un_grupo_que_no_es_de_whatsapp_o_fuera_del_alcance_se_rechaza(panel):
    with pytest.raises(ReglaIncumplida, match="invitación de WhatsApp"):
        panel.enlaces.guardar_grupo(panel.ana, panel.v5, "https://wa.me/59170000099")
    with pytest.raises(NoEncontrado):
        panel.enlaces.guardar_grupo(panel.ana, panel.calidad, GRUPO)
    with pytest.raises(PermisoDenegado):
        panel.enlaces.guardar_grupo(panel.admin, panel.v5, GRUPO)
    assert enlaces_web(panel) == {}


def test_los_enlaces_institucionales_los_cambia_el_coordinador(panel):
    panel.agregar_enlace("formulario_inscripcion", "https://formulario.ejemplo.cloud/")
    assert panel.enlaces.guardar_institucional(panel.coord, "formulario_inscripcion", "https://nuevo.ejemplo.cloud/")
    vigentes = panel.enlaces.institucionales(panel.coord)
    assert (vigentes["formulario_inscripcion"].url, vigentes["normas_posgrado"]) == ("https://nuevo.ejemplo.cloud/", None)
    panel.enlaces.retirar_institucional(panel.coord, "formulario_inscripcion")
    assert panel.enlaces.institucionales(panel.coord)["formulario_inscripcion"] is None
    with pytest.raises(NoEncontrado):
        panel.enlaces.guardar_institucional(panel.coord, "grupo_estudiantes", GRUPO)  # no es institucional
    with pytest.raises(PermisoDenegado):
        panel.enlaces.guardar_institucional(panel.ana, "normas_posgrado", "https://normas.ejemplo.bo/")
    with pytest.raises(ReglaIncumplida, match="https://"):
        panel.enlaces.guardar_institucional(panel.coord, "normas_posgrado", "http://normas.ejemplo.bo/")
