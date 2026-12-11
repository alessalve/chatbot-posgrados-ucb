"""Rutas del contenido académico y de los docentes, con su matriz de seguridad."""

from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.dominio.convocatorias import DatosConvocatoria
from tests.dobles_panel import crear_panel

CLAVE = "caballo correcto batería grapa"
COMPLETA = DatosConvocatoria(
    5, "Cochabamba", modalidad="virtual", fecha_inicio=date(2026, 12, 7), fecha_fin=date(2027, 3, 22),
    horario="Lunes y miércoles de 19:00 a 22:00", objetivo="Formar profesionales.")


@pytest.fixture
def panel():
    p = crear_panel()
    b = p.base
    p.coord_id = b.agregar_usuario("Coord", "coord@ucb.edu.bo", "coordinador", contrasena=CLAVE)
    p.ana_id = b.agregar_usuario("Ana", "ana@ucb.edu.bo", "responsable_academico", contrasena=CLAVE)
    b.agregar_usuario("Admin", "admin@ucb.edu.bo", "administrador", contrasena=CLAVE)
    b.estado.departamentos[1]["coordinador"] = p.coord_id
    b.estado.carreras[1]["responsable"] = p.ana_id
    p.v5 = p.agregar_convocatoria(10, 5, datos=COMPLETA, estado="inscripciones_abiertas", plan=True, modulos=3)
    p.ajena = p.agregar_convocatoria(20, 4, datos=replace(COMPLETA, numero_version=4), modulos=2)
    p.luis = p.agregar_docente("Ing. Luis Quispe", "Magíster")
    p.modulo = p.modulos(p.v5)[1].id
    p.ajeno = p.modulos(p.ajena)[0].id
    return p


def ingresar(panel, correo: str) -> TestClient:
    cliente = TestClient(panel.aplicacion(), follow_redirects=False)
    cliente.get("/panel/ingresar")
    respuesta = cliente.post("/panel/ingresar", data={"correo": correo, "contrasena": CLAVE,
                                                      "csrf": cliente.cookies["panel_csrf"]})
    assert respuesta.status_code == 303
    return cliente


def enviar(cliente: TestClient, ruta: str, datos):
    """`datos`: diccionario, o lista de pares cuando un campo se repite (las casillas de docentes)."""
    formulario: dict[str, list[str]] = {}
    for clave, valor in (datos.items() if isinstance(datos, dict) else datos):
        formulario.setdefault(clave, []).append(valor)
    formulario["csrf"] = [cliente.cookies["panel_csrf"]]
    return cliente.post(ruta, data=formulario)


def nombres(panel, convocatoria_id):
    return [m.datos.nombre for m in panel.modulos(convocatoria_id)]


# --- Recorridos ------------------------------------------------------------------------------------------


def test_agregar_un_modulo_con_dos_docentes(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    maria = panel.agregar_docente("Lic. María Ñuflo")
    respuesta = enviar(ana, f"/panel/convocatorias/{panel.v5}/contenido", [
        ("nombre", "Redes Seguras"), ("tipo", "1"), ("descripcion", "Diseño de redes."),
        ("docentes", str(panel.luis)), ("docentes", str(maria))])
    assert respuesta.status_code == 303 and respuesta.headers["location"].startswith(
        f"/panel/convocatorias/{panel.v5}/contenido#modulo-")
    pagina = ana.get(f"/panel/convocatorias/{panel.v5}/contenido").text
    assert "Se agregó «Redes Seguras» al final del contenido." in pagina
    assert "4. Redes Seguras" in pagina and "Ing. Luis Quispe, Lic. María Ñuflo" in pagina


def test_un_error_vuelve_a_mostrar_lo_escrito_y_lo_marcado(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    respuesta = enviar(ana, f"/panel/convocatorias/{panel.v5}/contenido", [
        ("nombre", ""), ("tipo", "1"), ("descripcion", "Lo que escribí."), ("docentes", str(panel.luis))])
    assert respuesta.status_code == 422 and "Escribe el nombre del módulo." in respuesta.text
    assert "Lo que escribí." in respuesta.text and f'value="{panel.luis}"\n             id="docente-{panel.luis}" checked' in respuesta.text


def test_editar_la_descripcion_de_un_modulo(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    assert "Descripción del módulo 2." in ana.get(f"/panel/modulos/{panel.modulo}").text
    respuesta = enviar(ana, f"/panel/modulos/{panel.modulo}", {"nombre": "Módulo 2", "tipo": "1",
                                                                "descripcion": "Texto nuevo del módulo."})
    assert "El chat ya responde con el texto nuevo." in ana.get(respuesta.headers["location"]).text
    assert panel.modulos(panel.v5)[1].datos.descripcion == "Texto nuevo del módulo."


def test_subir_bajar_y_eliminar_desde_la_pagina(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    enviar(ana, f"/panel/modulos/{panel.modulo}/subir", {})
    assert nombres(panel, panel.v5) == ["Módulo 2", "Módulo 1", "Módulo 3"]
    enviar(ana, f"/panel/modulos/{panel.modulo}/bajar", {})
    enviar(ana, f"/panel/modulos/{panel.modulo}/bajar", {})
    assert nombres(panel, panel.v5) == ["Módulo 1", "Módulo 3", "Módulo 2"]
    respuesta = enviar(ana, f"/panel/modulos/{panel.modulo}/eliminar", {})
    assert "Se eliminó «Módulo 2»." in ana.get(respuesta.headers["location"]).text
    assert nombres(panel, panel.v5) == ["Módulo 1", "Módulo 3"]


def test_el_primero_no_ofrece_subir_y_un_modulo_sin_descripcion_se_senala(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    enviar(ana, f"/panel/modulos/{panel.modulo}", {"nombre": "Módulo 2", "tipo": "1", "descripcion": ""})
    pagina = ana.get(f"/panel/convocatorias/{panel.v5}/contenido").text
    assert 'disabled\n                  aria-label="Subir «Módulo 1»"' in pagina
    assert "Sin descripción: el chat no puede explicar qué se ve en este módulo." in pagina


def test_eliminar_el_unico_modulo_de_una_abierta_se_explica(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    for modulo in panel.modulos(panel.v5)[1:]:
        enviar(ana, f"/panel/modulos/{modulo.id}/eliminar", {})
    unico = panel.modulos(panel.v5)[0].id
    respuesta = enviar(ana, f"/panel/modulos/{unico}/eliminar", {})
    assert "Es el único módulo" in ana.get(respuesta.headers["location"]).text
    assert nombres(panel, panel.v5) == ["Módulo 1"]


def test_la_ficha_de_la_convocatoria_lleva_al_contenido(panel):
    pagina = ingresar(panel, "ana@ucb.edu.bo").get(f"/panel/convocatorias/{panel.v5}").text
    assert f'href="/panel/convocatorias/{panel.v5}/contenido"' in pagina and "(3 módulos)" in pagina


def test_registrar_buscar_editar_y_eliminar_un_docente(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    registrado = enviar(ana, "/panel/docentes", {"nombre_completo": " Dra.  Rocío Gutiérrez ",
                                                 "grado_academico": "", "telefono": "7123 4567"})
    assert "Se registró a Dra. Rocío Gutiérrez." in ana.get(registrado.headers["location"]).text
    encontrado = ana.get("/panel/docentes", params={"q": "rocio"}).text
    assert "Dra. Rocío Gutiérrez" in encontrado and "Ing. Luis Quispe" not in encontrado
    rocio = max(panel.base.estado.docentes)
    assert panel.base.estado.docentes[rocio].telefono == "+59171234567"
    enviar(ana, f"/panel/docentes/{rocio}", {"nombre_completo": "Dra. Rocío Gutiérrez", "grado_academico": "PhD",
                                              "telefono": ""})
    assert panel.base.estado.docentes[rocio].grado_academico == "PhD"
    eliminado = enviar(ana, f"/panel/docentes/{rocio}/eliminar", {})
    assert eliminado.headers["location"] == "/panel/docentes" and rocio not in panel.base.estado.docentes


def test_un_celular_mal_escrito_vuelve_al_formulario(panel):
    respuesta = enviar(ingresar(panel, "ana@ucb.edu.bo"), "/panel/docentes",
                       {"nombre_completo": "Dra. Rocío Gutiérrez", "telefono": "123"})
    assert respuesta.status_code == 422 and "8 dígitos" in respuesta.text and "Dra. Rocío Gutiérrez" in respuesta.text


def test_un_docente_que_dicta_muestra_donde_y_no_ofrece_eliminar(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    enviar(ana, f"/panel/modulos/{panel.modulo}", [("nombre", "Módulo 2"), ("tipo", "1"),
                                                    ("docentes", str(panel.luis))])
    pagina = ana.get(f"/panel/docentes/{panel.luis}").text
    assert "Diplomado en Ciberseguridad · versión 5 · Módulo 2" in pagina and "Eliminar docente" not in pagina
    respuesta = enviar(ana, f"/panel/docentes/{panel.luis}/eliminar", {})
    assert "Quítalo primero de esos módulos." in ana.get(respuesta.headers["location"]).text


def test_el_menu_muestra_docentes_a_quien_edita_programas(panel):
    assert 'href="/panel/docentes"' in ingresar(panel, "ana@ucb.edu.bo").get("/panel/inicio").text
    assert 'href="/panel/docentes"' not in ingresar(panel, "admin@ucb.edu.bo").get("/panel/inicio").text


# --- Matriz de seguridad ------------------------------------------------------------------------------

LECTURAS = ["/panel/convocatorias/{v5}/contenido", "/panel/modulos/{modulo}", "/panel/docentes",
            "/panel/docentes/nuevo", "/panel/docentes/{luis}"]
ESCRITURAS = ["/panel/convocatorias/{v5}/contenido", "/panel/modulos/{modulo}", "/panel/modulos/{modulo}/subir",
              "/panel/modulos/{modulo}/bajar", "/panel/modulos/{modulo}/eliminar", "/panel/docentes",
              "/panel/docentes/{luis}", "/panel/docentes/{luis}/eliminar"]
DATOS = {"nombre": "X", "tipo": "1", "descripcion": "Y", "nombre_completo": "Z"}


def ruta(plantilla: str, panel) -> str:
    return plantilla.format(v5=panel.v5, modulo=panel.modulo, luis=panel.luis)


def datos_de_negocio(panel) -> str:
    e = panel.base.estado
    return repr((e.modulos, e.docentes))


@pytest.mark.parametrize("plantilla", LECTURAS)
def test_sin_sesion_lleva_al_ingreso(panel, plantilla):
    respuesta = TestClient(panel.aplicacion(), follow_redirects=False).get(ruta(plantilla, panel))
    assert respuesta.headers["location"] == "/panel/ingresar"


@pytest.mark.parametrize("plantilla", ESCRITURAS)
def test_sin_token_csrf_no_se_modifica_nada(panel, plantilla):
    cliente = ingresar(panel, "coord@ucb.edu.bo")
    antes = datos_de_negocio(panel)
    respuesta = cliente.post(ruta(plantilla, panel), data=DATOS)
    assert respuesta.status_code == 403 and datos_de_negocio(panel) == antes


@pytest.mark.parametrize("plantilla", LECTURAS)
def test_el_administrador_no_entra(panel, plantilla):
    assert ingresar(panel, "admin@ucb.edu.bo").get(ruta(plantilla, panel)).status_code == 403


@pytest.mark.parametrize("plantilla", ESCRITURAS)
def test_el_administrador_no_modifica_nada(panel, plantilla):
    cliente = ingresar(panel, "admin@ucb.edu.bo")
    antes = datos_de_negocio(panel)
    assert enviar(cliente, ruta(plantilla, panel), DATOS).status_code == 403
    assert datos_de_negocio(panel) == antes


@pytest.mark.parametrize("plantilla", ["/panel/convocatorias/{ajena}/contenido", "/panel/modulos/{ajeno}",
                                       "/panel/modulos/{ajeno}/subir", "/panel/modulos/{ajeno}/bajar",
                                       "/panel/modulos/{ajeno}/eliminar"])
def test_fuera_de_su_alcance_se_responde_404(panel, plantilla):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    url = plantilla.format(ajena=panel.ajena, ajeno=panel.ajeno)
    antes = datos_de_negocio(panel)
    if not url.endswith(("subir", "bajar", "eliminar")):  # esas tres solo se envían, no se leen
        assert ana.get(url).status_code == 404
    assert enviar(ana, url, DATOS).status_code == 404
    assert datos_de_negocio(panel) == antes


@pytest.mark.parametrize("url", ["/panel/modulos/999999", "/panel/docentes/999999", "/panel/modulos/abc",
                                 "/panel/convocatorias/999999/contenido"])
def test_lo_que_no_existe_responde_404(panel, url):
    assert ingresar(panel, "coord@ucb.edu.bo").get(url).status_code == 404


@pytest.mark.parametrize("plantilla", LECTURAS)
def test_con_permiso_cada_pagina_responde(panel, plantilla):
    assert ingresar(panel, "coord@ucb.edu.bo").get(ruta(plantilla, panel)).status_code == 200
