"""Rutas de interesados y planillas (etapa 7), con su matriz de seguridad."""

import pytest

from tests.test_panel_planillas import Libro, panel  # noqa: F401  (la misma preparación)
from tests.test_panel_rutas_archivos import enviar, ingresar, seguir

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def test_el_menu_y_el_listado(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    inicio = ana.get("/panel/", follow_redirects=True).text
    assert 'href="/panel/interesados"' in inicio
    pagina = ana.get("/panel/interesados").text
    assert "Luis" in pagina and "Rosa" in pagina and "Marta" not in pagina  # Marta: fuera de su alcance
    assert 'href="/panel/interesados/planilla' in pagina and 'href="/panel/planillas"' in pagina


def test_el_administrador_no_ve_el_menu_ni_la_lista(panel):
    admin = ingresar(panel, "admin@ucb.edu.bo")
    assert 'href="/panel/interesados"' not in admin.get("/panel/", follow_redirects=True).text
    assert admin.get("/panel/interesados").status_code == 403
    assert admin.get("/panel/interesados/planilla").status_code == 403
    assert admin.get(f"/panel/interesados/{panel.luis}").status_code == 403


def test_la_ficha_fuera_del_alcance_es_404(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    assert ana.get(f"/panel/interesados/{panel.marta}").status_code == 404
    respuesta = enviar(ana, f"/panel/interesados/{panel.marta}", {"nombres": "X", "telefono": "70000094",
                                                                   "revision": "1"})
    assert respuesta.status_code == 404
    assert panel.base.estado.personas[panel.marta]["datos"].nombres == "Marta"


def test_registrar_desde_el_panel(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    assert "Registrar persona" in ana.get("/panel/interesados/nueva").text
    respuesta = enviar(ana, "/panel/interesados", {"nombres": "Carla", "telefono": "70000096",
                                                   "convocatoria": str(panel.v5), "estado": "contactado"})
    pagina = seguir(ana, respuesta)
    assert "Persona registrada." in pagina and "Carla" in pagina and "Confirmar inscripción" in pagina


def test_registrar_con_error_conserva_lo_escrito(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    respuesta = enviar(ana, "/panel/interesados", {"nombres": "Carla", "telefono": "123",
                                                   "convocatoria": str(panel.v5)})
    assert respuesta.status_code == 422 and "8 dígitos" in respuesta.text and 'value="Carla"' in respuesta.text


def test_editar_con_una_revision_vieja_es_409(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    datos = {"nombres": "Luis", "telefono": "70000091", "apellidos": "Mamani", "revision": "1"}
    assert "Datos guardados." in seguir(ana, enviar(ana, f"/panel/interesados/{panel.luis}", datos))
    respuesta = enviar(ana, f"/panel/interesados/{panel.luis}", {**datos, "apellidos": "Quispe"})
    assert respuesta.status_code == 409
    assert panel.base.estado.personas[panel.luis]["datos"].apellidos == "Mamani"


def test_seguimiento_e_inscripcion_desde_la_ficha(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    [fila] = panel.filas(panel.luis)
    ruta = f"/panel/interesados/{panel.luis}"
    assert "Seguimiento guardado." in seguir(ana, enviar(
        ana, f"{ruta}/intereses/{fila.interes_id}", {"estado": "contactado", "notas": "Llamar", "revision": "1"}))
    assert "Inscripción confirmada." in seguir(ana, enviar(
        ana, f"{ruta}/inscripciones/{panel.v5}", {"perfil": "2", "fecha_inscripcion": "2026-12-05"}))
    pagina = ana.get(ruta).text
    assert "Retirar la inscripción" in pagina
    assert "Queda en su historial" in seguir(ana, enviar(ana, f"{ruta}/inscripciones/{panel.v5}/retirar", {}))
    assert [f.estado_inscripcion for f in panel.filas(panel.luis)] == ["retirada"]


def test_sin_csrf_no_se_guarda(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    respuesta = ana.post(f"/panel/interesados/{panel.luis}/inscripciones/{panel.v5}", data={"perfil": "2"})
    assert respuesta.status_code == 403 and panel.base.estado.inscripciones == {}


def test_descargar_editar_y_subir_la_planilla(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = coord.get("/panel/interesados/planilla")
    assert respuesta.status_code == 200 and respuesta.headers["content-type"] == XLSX
    assert "no-store" in respuesta.headers["cache-control"]
    assert respuesta.headers["content-disposition"].startswith("attachment;")
    libro = Libro(respuesta.content)
    libro.poner("V5", "Luis", "Apellidos", "Mamani")
    libro.poner("V5", "Eva", "Estado del interés", "Contactado")
    libro.poner("V5", "Juan", "Notas", "=1+1")
    previa = enviar(coord, "/panel/planillas", {}, ("seguimiento.xlsx", libro.bytes(), XLSX))
    assert previa.status_code == 200
    assert "Todavía no se guardó nada" in previa.text and "Aplicar 2 fila(s)" in previa.text
    assert "fórmula" in previa.text
    [ruta] = list(panel.almacen.guardados)
    hecho = enviar(coord, "/panel/planillas/confirmar", {"ruta": ruta})
    assert "Planilla aplicada: 2 fila(s)" in hecho.text
    assert panel.base.estado.personas[panel.luis]["datos"].apellidos == "Mamani"


def test_descartar_la_planilla(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    libro = Libro(coord.get("/panel/interesados/planilla").content)
    libro.poner("V5", "Luis", "Notas", "Llamar")
    enviar(coord, "/panel/planillas", {}, ("seguimiento.xlsx", libro.bytes(), XLSX))
    [ruta] = list(panel.almacen.guardados)
    assert "no se aplicó nada" in seguir(coord, enviar(coord, "/panel/planillas/descartar", {"ruta": ruta}))
    assert panel.almacen.guardados == {}
    assert [f.notas for f in panel.filas(panel.luis)] == [None]


def test_subir_algo_que_no_es_la_planilla(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = enviar(coord, "/panel/planillas", {}, ("afiche.pdf", b"%PDF-1.7", "application/pdf"))
    assert respuesta.status_code == 422 and "no es una planilla de Excel" in respuesta.text


@pytest.mark.parametrize("ruta", ["/panel/planillas", "/panel/interesados/nueva"])
def test_el_administrador_no_usa_las_paginas_de_carga(panel, ruta):
    assert ingresar(panel, "admin@ucb.edu.bo").get(ruta).status_code == 403
