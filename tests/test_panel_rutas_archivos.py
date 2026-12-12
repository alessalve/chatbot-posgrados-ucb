"""Rutas de archivos, QR de pago y enlaces (etapa 6), con su matriz de seguridad."""

import pytest
from fastapi.testclient import TestClient

from tests.dobles_panel import JPEG, PDF, PNG, TAMANO_MAXIMO_PRUEBAS, crear_panel

CLAVE = "caballo correcto batería grapa"
GRUPO = "https://chat.whatsapp.com/AbCdEfGhIjKlMnOpQrStUv"


@pytest.fixture
def panel():
    p = crear_panel()
    b = p.base
    p.coord_id = b.agregar_usuario("Coord", "coord@ucb.edu.bo", "coordinador", contrasena=CLAVE)
    p.ana_id = b.agregar_usuario("Ana", "ana@ucb.edu.bo", "responsable_academico", contrasena=CLAVE)
    b.agregar_usuario("Admin", "admin@ucb.edu.bo", "administrador", contrasena=CLAVE)
    b.estado.departamentos[1]["coordinador"] = p.coord_id
    b.estado.carreras[1]["responsable"] = p.ana_id
    p.v5 = p.agregar_convocatoria(10, 5, estado="inscripciones_abiertas")
    p.calidad = p.agregar_convocatoria(20, 4, estado="inscripciones_abiertas")  # fuera del alcance de Ana
    p.brochure = p.agregar_archivo("brochure", "Brochure V5", PDF, p.v5)
    p.brochure_calidad = p.agregar_archivo("brochure", "Brochure de Calidad", PDF + b"c", p.calidad)
    p.guia = p.agregar_archivo("guia_titulacion", "Guía de titulación", PDF + b"g")
    p.qr = p.agregar_qr(PNG)
    p.formulario = p.agregar_enlace("formulario_inscripcion", "https://formulario.ejemplo.cloud/")
    return p


def ingresar(panel, correo: str) -> TestClient:
    cliente = TestClient(panel.aplicacion(), follow_redirects=False)
    cliente.get("/panel/ingresar")
    respuesta = cliente.post("/panel/ingresar", data={"correo": correo, "contrasena": CLAVE,
                                                      "csrf": cliente.cookies["panel_csrf"]})
    assert respuesta.status_code == 303
    return cliente


def enviar(cliente: TestClient, ruta: str, datos: dict[str, str], archivo: tuple | None = None):
    archivos = {"archivo": archivo} if archivo else None
    return cliente.post(ruta, data={**datos, "csrf": cliente.cookies["panel_csrf"]}, files=archivos)


def seguir(cliente: TestClient, respuesta) -> str:
    assert respuesta.status_code == 303, respuesta.text
    return cliente.get(respuesta.headers["location"]).text


def estado(panel):
    e = panel.base.estado
    return repr((e.archivos, e.enlaces_web, e.medios, e.requisitos))


# --- Archivos de una convocatoria ---------------------------------------------------------------------


def test_la_pagina_de_la_convocatoria_muestra_su_material_y_el_grupo_opcional(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    pagina = ana.get(f"/panel/convocatorias/{panel.v5}/archivos").text
    assert "Brochure V5" in pagina and "Grupo de WhatsApp de estudiantes (opcional)" in pagina
    assert 'enctype="multipart/form-data"' in pagina and "Hasta 64 KB" in pagina
    assert f'href="/panel/convocatorias/{panel.v5}/archivos"' in ana.get(f"/panel/convocatorias/{panel.v5}").text


def test_subir_un_brochure_reemplaza_al_vigente(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    respuesta = enviar(ana, f"/panel/convocatorias/{panel.v5}/archivos", {"tipo": "brochure", "titulo": "Brochure 2027"},
                       ("Brochure 2027.pdf", PDF + b"nuevo", "application/pdf"))
    assert "Archivo publicado. El chat ya lo envía a quien lo pida. Si había otro brochure, quedó retirado." in \
        seguir(ana, respuesta)
    vigentes = [a.titulo for a in panel.base.estado.archivos.values() if a.convocatoria_id == panel.v5 and a.vigente]
    assert vigentes == ["Brochure 2027"]


def test_un_pdf_falso_vuelve_con_el_mensaje_y_el_titulo_escrito(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    antes = estado(panel)
    respuesta = enviar(coord, f"/panel/convocatorias/{panel.v5}/archivos", {"tipo": "brochure", "titulo": "Mi brochure"},
                       ("brochure.pdf", b"<html>no soy un pdf</html>", "application/pdf"))
    assert respuesta.status_code == 422
    assert "no es PDF, PNG o JPEG, aunque su nombre lo diga" in respuesta.text and 'value="Mi brochure"' in respuesta.text
    assert estado(panel) == antes


def test_sin_archivo_se_pide_elegir_uno(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = enviar(coord, f"/panel/convocatorias/{panel.v5}/archivos", {"tipo": "afiche", "titulo": "Afiche"})
    assert respuesta.status_code == 422 and "Elige un archivo" in respuesta.text


def test_un_cuerpo_mayor_que_el_maximo_se_corta_con_413(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    antes = estado(panel)
    grande = PDF + b"x" * (TAMANO_MAXIMO_PRUEBAS + 128 * 1024)
    respuesta = enviar(coord, f"/panel/convocatorias/{panel.v5}/archivos", {"tipo": "brochure", "titulo": "Grande"},
                       ("grande.pdf", grande, "application/pdf"))
    assert respuesta.status_code == 413 and "pesa más de lo permitido" in respuesta.text
    assert estado(panel) == antes


def test_ver_un_archivo_lo_entrega_con_su_tipo_y_nombre(panel):
    respuesta = ingresar(panel, "ana@ucb.edu.bo").get(f"/panel/archivos/{panel.brochure}")
    assert respuesta.status_code == 200 and respuesta.content == PDF
    assert respuesta.headers["content-type"] == "application/pdf"
    assert respuesta.headers["content-disposition"] == "inline; filename*=UTF-8''Brochure%20V5.pdf"
    assert respuesta.headers["x-content-type-options"] == "nosniff"


def test_reemplazar_y_retirar_vuelven_a_la_pagina_de_la_convocatoria(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    respuesta = enviar(ana, f"/panel/archivos/{panel.brochure}/reemplazar", {"titulo": "Brochure corregido"},
                       ("b.jpg", JPEG, "image/jpeg"))
    assert respuesta.headers["location"] == f"/panel/convocatorias/{panel.v5}/archivos"
    assert "Se reemplazó «Brochure V5». El chat ya envía el archivo nuevo" in ana.get(respuesta.headers["location"]).text
    [nuevo] = [i for i, a in panel.base.estado.archivos.items() if a.titulo == "Brochure corregido"]
    assert "Se retiró «Brochure corregido»: el chat ya no lo envía" in seguir(
        ana, enviar(ana, f"/panel/archivos/{nuevo}/retirar", {}))
    repetido = enviar(ana, f"/panel/archivos/{nuevo}/retirar", {})
    assert "ya está retirado" in seguir(ana, repetido)


def test_reemplazar_con_el_mismo_archivo_se_rechaza(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = enviar(coord, f"/panel/archivos/{panel.brochure}/reemplazar", {"titulo": "Igual"},
                       ("b.pdf", PDF, "application/pdf"))
    assert "Ese mismo archivo ya está publicado como «Brochure V5»" in seguir(coord, respuesta)
    assert panel.base.estado.archivos[panel.brochure].vigente


# --- Grupo de WhatsApp --------------------------------------------------------------------------------


def test_guardar_y_retirar_el_grupo(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    url = f"/panel/convocatorias/{panel.v5}/grupo"
    malo = enviar(ana, url, {"url": "https://wa.me/59170000099"})
    assert malo.status_code == 422 and "invitación de WhatsApp" in malo.text and "https://wa.me/59170000099" in malo.text
    assert "Enlace del grupo guardado" in seguir(ana, enviar(ana, url, {"url": GRUPO}))
    assert GRUPO in ana.get(f"/panel/convocatorias/{panel.v5}/archivos").text
    assert "no hubo cambios" in seguir(ana, enviar(ana, url, {"url": GRUPO}))
    assert "Se retiró el enlace del grupo" in seguir(ana, enviar(ana, url + "/retirar", {}))


# --- Institucionales, QR y enlaces ----------------------------------------------------------------------


def test_la_guia_nueva_se_publica_y_la_anterior_queda_entre_los_retirados(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = enviar(coord, "/panel/archivos", {"tipo": "guia_titulacion", "titulo": "Guía 2027"},
                       ("guia.pdf", PDF + b"2027", "application/pdf"))
    pagina = seguir(coord, respuesta)
    assert "Guía publicada" in pagina and "Retirados (1)" in pagina and "Guía 2027" in pagina


def test_el_qr_se_registra_reemplaza_y_elimina_desde_medios_de_pago(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    pdf = enviar(coord, "/panel/medios-pago/qr", {"titulo": "QR"}, ("qr.pdf", PDF + b"q", "application/pdf"))
    assert "QR de pago: solo se admite PNG o JPEG" in seguir(coord, pdf)
    assert "QR registrado y habilitado" in seguir(coord, enviar(coord, "/panel/medios-pago/qr", {"titulo": "QR 2"},
                                                                 ("qr.jpg", JPEG, "image/jpeg")))
    archivo_qr = panel.base.estado.medios[panel.qr]["archivo_id"]
    reemplazo = enviar(coord, f"/panel/archivos/{archivo_qr}/reemplazar", {"titulo": "QR nuevo"},
                       ("qr.png", PNG + b"n", "image/png"))
    assert reemplazo.headers["location"] == "/panel/medios-pago"
    suelto = enviar(coord, f"/panel/archivos/{panel.base.estado.medios[panel.qr]['archivo_id']}/retirar", {})
    assert "Este QR es de un medio de pago" in seguir(coord, suelto)
    assert "Se eliminó el QR" in seguir(coord, enviar(coord, f"/panel/medios-pago/{panel.qr}/qr/eliminar", {}))
    assert panel.qr not in panel.base.estado.medios


def test_los_enlaces_institucionales_se_cambian_y_se_retiran(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    pagina = coord.get("/panel/enlaces").text
    assert "https://formulario.ejemplo.cloud/" in pagina and "Normas Específicas de Postgrado" in pagina
    malo = enviar(coord, "/panel/enlaces/normas_posgrado", {"url": "http://normas.ejemplo.bo"})
    assert malo.status_code == 422 and "https://" in malo.text
    assert "El chat ya publica el nuevo «Normas Específicas de Postgrado»" in seguir(
        coord, enviar(coord, "/panel/enlaces/normas_posgrado", {"url": "https://normas.ejemplo.bo/normas.pdf"}))
    assert "Se retiró el enlace" in seguir(coord, enviar(coord, "/panel/enlaces/formulario_inscripcion/retirar", {}))
    assert "No hay enlace vigente: el chat no lo ofrece." in coord.get("/panel/enlaces").text


def test_el_requisito_se_liga_a_una_plantilla(panel):
    plantilla = panel.agregar_archivo("plantilla", "Formulario de titulación", PDF + b"p")
    coord = ingresar(panel, "coord@ucb.edu.bo")
    assert "Formulario de titulación" in coord.get("/panel/inscripcion/requisitos/nuevo").text
    respuesta = enviar(coord, "/panel/inscripcion/requisitos", {"tipo": "", "documento": "Formulario firmado",
                                                                "plantilla": str(plantilla)})
    assert respuesta.status_code == 303
    [requisito] = panel.base.estado.requisitos.values()
    assert requisito["datos"].archivo_id == plantilla
    assert "Se adjunta con: Formulario firmado" in coord.get("/panel/archivos").text


# --- Matriz de seguridad ---------------------------------------------------------------------------------

# Lecturas de la responsable (su convocatoria) y del coordinador (lo institucional).
LECTURAS_DE_CONVOCATORIA = ["/panel/convocatorias/{v5}/archivos", "/panel/archivos/{brochure}"]
LECTURAS_INSTITUCIONALES = ["/panel/archivos", "/panel/enlaces", "/panel/archivos/{guia}"]
ESCRITURAS_DE_CONVOCATORIA = ["/panel/convocatorias/{v5}/archivos", "/panel/convocatorias/{v5}/grupo",
                              "/panel/convocatorias/{v5}/grupo/retirar", "/panel/archivos/{brochure}/reemplazar",
                              "/panel/archivos/{brochure}/retirar"]
ESCRITURAS_INSTITUCIONALES = ["/panel/archivos", "/panel/archivos/{guia}/reemplazar", "/panel/archivos/{guia}/retirar",
                              "/panel/medios-pago/qr", "/panel/medios-pago/{qr}/qr/eliminar",
                              "/panel/enlaces/formulario_inscripcion", "/panel/enlaces/formulario_inscripcion/retirar"]
DATOS = {"tipo": "brochure", "titulo": "Nuevo", "url": GRUPO}
ARCHIVO = ("nuevo.png", PNG + b"matriz", "image/png")


def ruta(plantilla: str, panel) -> str:
    return plantilla.format(v5=panel.v5, brochure=panel.brochure, guia=panel.guia, qr=panel.qr)


@pytest.mark.parametrize("plantilla", LECTURAS_DE_CONVOCATORIA + LECTURAS_INSTITUCIONALES)
def test_sin_sesion_lleva_al_ingreso(panel, plantilla):
    respuesta = TestClient(panel.aplicacion(), follow_redirects=False).get(ruta(plantilla, panel))
    assert respuesta.headers["location"] == "/panel/ingresar"


@pytest.mark.parametrize("plantilla", ESCRITURAS_DE_CONVOCATORIA + ESCRITURAS_INSTITUCIONALES)
def test_sin_token_csrf_no_se_modifica_nada(panel, plantilla):
    cliente = ingresar(panel, "coord@ucb.edu.bo")
    antes = estado(panel)
    respuesta = cliente.post(ruta(plantilla, panel), data=DATOS, files={"archivo": ARCHIVO})
    assert respuesta.status_code == 403
    assert estado(panel) == antes


@pytest.mark.parametrize("plantilla", LECTURAS_DE_CONVOCATORIA + LECTURAS_INSTITUCIONALES)
def test_el_administrador_no_entra(panel, plantilla):
    assert ingresar(panel, "admin@ucb.edu.bo").get(ruta(plantilla, panel)).status_code == 403


@pytest.mark.parametrize("plantilla", LECTURAS_INSTITUCIONALES)
def test_lo_institucional_es_solo_del_coordinador(panel, plantilla):
    assert ingresar(panel, "ana@ucb.edu.bo").get(ruta(plantilla, panel)).status_code == 403


@pytest.mark.parametrize("correo", ["ana@ucb.edu.bo", "admin@ucb.edu.bo"])
@pytest.mark.parametrize("plantilla", ESCRITURAS_INSTITUCIONALES)
def test_solo_el_coordinador_modifica_lo_institucional(panel, correo, plantilla):
    cliente = ingresar(panel, correo)
    antes = estado(panel)
    assert enviar(cliente, ruta(plantilla, panel), DATOS, ARCHIVO).status_code == 403
    assert estado(panel) == antes


@pytest.mark.parametrize("plantilla", ESCRITURAS_DE_CONVOCATORIA)
def test_el_administrador_no_modifica_archivos_de_convocatoria(panel, plantilla):
    cliente = ingresar(panel, "admin@ucb.edu.bo")
    antes = estado(panel)
    assert enviar(cliente, ruta(plantilla, panel), DATOS, ARCHIVO).status_code == 403
    assert estado(panel) == antes


@pytest.mark.parametrize("plantilla", ["/panel/convocatorias/{calidad}/archivos", "/panel/archivos/{brochure_calidad}"])
def test_fuera_del_alcance_responde_404_al_leer(panel, plantilla):
    url = plantilla.format(calidad=panel.calidad, brochure_calidad=panel.brochure_calidad)
    assert ingresar(panel, "ana@ucb.edu.bo").get(url).status_code == 404


@pytest.mark.parametrize("plantilla", ["/panel/convocatorias/{calidad}/archivos", "/panel/convocatorias/{calidad}/grupo",
                                       "/panel/convocatorias/{calidad}/grupo/retirar",
                                       "/panel/archivos/{brochure_calidad}/reemplazar",
                                       "/panel/archivos/{brochure_calidad}/retirar"])
def test_fuera_del_alcance_responde_404_y_no_cambia_nada(panel, plantilla):
    cliente = ingresar(panel, "ana@ucb.edu.bo")
    antes = estado(panel)
    url = plantilla.format(calidad=panel.calidad, brochure_calidad=panel.brochure_calidad)
    assert enviar(cliente, url, DATOS, ARCHIVO).status_code == 404
    assert estado(panel) == antes


@pytest.mark.parametrize("url", ["/panel/archivos/999999", "/panel/archivos/abc", "/panel/convocatorias/999999/archivos",
                                 "/panel/enlaces/grupo_estudiantes/retirar"])
def test_lo_que_no_existe_responde_404(panel, url):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = enviar(coord, url, {}) if url.endswith("retirar") else coord.get(url)
    assert respuesta.status_code == 404


@pytest.mark.parametrize("plantilla", LECTURAS_DE_CONVOCATORIA + LECTURAS_INSTITUCIONALES)
def test_con_permiso_cada_pagina_responde(panel, plantilla):
    assert ingresar(panel, "coord@ucb.edu.bo").get(ruta(plantilla, panel)).status_code == 200


def test_el_menu_del_coordinador_lleva_a_archivos_y_enlaces(panel):
    inicio = ingresar(panel, "coord@ucb.edu.bo").get("/panel/inicio").text
    assert 'href="/panel/archivos"' in inicio and 'href="/panel/enlaces"' in inicio
    assert 'href="/panel/archivos"' not in ingresar(panel, "ana@ucb.edu.bo").get("/panel/inicio").text
