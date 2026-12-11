"""Rutas de programas, convocatorias y asignaciones, con su matriz de seguridad."""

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
    p.beto_id = b.agregar_usuario("Beto", "beto@ucb.edu.bo", "responsable_academico", contrasena=CLAVE)
    b.agregar_usuario("Admin", "admin@ucb.edu.bo", "administrador", contrasena=CLAVE)
    b.estado.departamentos[1]["coordinador"] = p.coord_id
    b.estado.carreras[1]["responsable"] = p.ana_id
    b.estado.carreras[2]["responsable"] = p.beto_id
    p.v5 = p.agregar_convocatoria(10, 5, datos=COMPLETA, estado="inscripciones_abiertas", plan=True, modulos=6)
    p.ajena = p.agregar_convocatoria(20, 4, datos=replace(COMPLETA, numero_version=4))
    return p


def ingresar(panel, correo: str) -> TestClient:
    cliente = TestClient(panel.aplicacion(), follow_redirects=False)
    cliente.get("/panel/ingresar")
    respuesta = cliente.post("/panel/ingresar", data={"correo": correo, "contrasena": CLAVE,
                                                      "csrf": cliente.cookies["panel_csrf"]})
    assert respuesta.status_code == 303
    return cliente


def formulario(datos: DatosConvocatoria, **extra) -> dict[str, str]:
    campos = {
        "numero_version": str(datos.numero_version), "sede": datos.sede or "", "modalidad": datos.modalidad or "",
        "fecha_inicio": datos.fecha_inicio.isoformat() if datos.fecha_inicio else "",
        "fecha_fin": datos.fecha_fin.isoformat() if datos.fecha_fin else "",
        "horario": datos.horario or "", "objetivo": datos.objetivo or "",
    }
    return {**campos, **extra}


def enviar(cliente: TestClient, ruta: str, datos: dict[str, str]):
    return cliente.post(ruta, data={**datos, "csrf": cliente.cookies["panel_csrf"]})


# --- Recorrido principal ------------------------------------------------------------------------------


def test_duplicar_completar_y_publicar_la_siguiente_version(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    respuesta = enviar(ana, f"/panel/convocatorias/{panel.v5}/duplicar", {})
    v6_url = respuesta.headers["location"]
    ficha = ana.get(v6_url).text
    assert "Se creó la versión 6 como borrador" in ficha and "Falta: la fecha de inicio" in ficha
    v6 = int(v6_url.rsplit("/", 1)[1])

    guardado = enviar(ana, v6_url, formulario(replace(COMPLETA, numero_version=6, fecha_inicio=date(2027, 7, 5),
                                                      fecha_fin=date(2027, 12, 20)), revision="1"))
    assert guardado.headers["location"] == v6_url and "Cambios guardados." in ana.get(v6_url).text

    publicada = enviar(ana, f"{v6_url}/estado", {"destino": "inscripciones_abiertas", "revision": "2"})
    assert "pasó a «Inscripciones abiertas»" in ana.get(publicada.headers["location"]).text
    assert panel.base.estado.convocatorias[v6]["estado"] == "inscripciones_abiertas"


def test_publicar_con_datos_faltantes_explica_que_falta(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    v6_url = enviar(ana, f"/panel/convocatorias/{panel.v5}/duplicar", {}).headers["location"]
    respuesta = enviar(ana, f"{v6_url}/estado", {"destino": "inscripciones_abiertas", "revision": "1"})
    assert "falta: la fecha de inicio, la fecha de conclusión" in ana.get(respuesta.headers["location"]).text


def test_dos_ventanas_editando_lo_mismo_dan_el_aviso_de_conflicto(panel):
    ana, coord = ingresar(panel, "ana@ucb.edu.bo"), ingresar(panel, "coord@ucb.edu.bo")
    url = f"/panel/convocatorias/{panel.v5}"
    assert 'name="revision" value="1"' in ana.get(url).text and 'name="revision" value="1"' in coord.get(url).text
    enviar(ana, url, formulario(COMPLETA, horario="Sábados", revision="1"))
    respuesta = enviar(coord, url, formulario(COMPLETA, horario="Domingos", revision="1"))
    assert "Otra persona guardó cambios" in coord.get(respuesta.headers["location"]).text
    assert panel.base.estado.convocatorias[panel.v5]["datos"].horario == "Sábados"


def test_un_error_de_datos_conserva_lo_escrito(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    respuesta = enviar(ana, f"/panel/convocatorias/{panel.v5}",
                       formulario(COMPLETA, fecha_fin="2026-01-01", horario="Texto nuevo", revision="1"))
    assert respuesta.status_code == 422 and "anterior a la de inicio" in respuesta.text
    assert 'value="Texto nuevo"' in respuesta.text


@pytest.mark.parametrize(("campo", "valor", "mensaje"), [
    ("fecha_inicio", "07/12/2026", "no es una fecha válida"),
    ("horas_academicas", "muchas", "número entero"),
    ("numero_version", "-1", "número entero"),
])
def test_valores_mal_escritos_se_explican(panel, campo, valor, mensaje):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    respuesta = enviar(ana, f"/panel/convocatorias/{panel.v5}", formulario(COMPLETA, revision="1", **{campo: valor}))
    assert respuesta.status_code == 422 and mensaje in respuesta.text


def test_crear_una_convocatoria_y_eliminar_el_borrador(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    nueva = ana.get("/panel/convocatorias/nueva", params={"programa": 11})
    assert 'value="1"' in nueva.text  # primera versión del programa 11
    creada = enviar(ana, "/panel/convocatorias", formulario(DatosConvocatoria(1, "Cochabamba"), programa="11"))
    url = creada.headers["location"]
    assert "quedó guardada como borrador" in ana.get(url).text
    eliminada = enviar(ana, f"{url}/eliminar", {})
    assert eliminada.headers["location"] == "/panel/convocatorias"
    assert "Se eliminó el borrador" in ana.get("/panel/convocatorias").text


def test_registrar_un_programa_lleva_a_su_primera_convocatoria(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    pagina = ana.get("/panel/programas/nuevo").text
    assert "Carrera: Ingeniería de Sistemas" in pagina and "Ingeniería Industrial" not in pagina
    respuesta = enviar(ana, "/panel/programas", {"nombre": "Diplomado en Nube", "tipo": "1", "lugar": "1:1"})
    assert respuesta.headers["location"].startswith("/panel/convocatorias/nueva?programa=")
    assert "Diplomado en Nube" in ana.get(respuesta.headers["location"]).text


def test_los_filtros_de_la_lista(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    todas = coord.get("/panel/convocatorias").text
    assert "Diplomado en Ciberseguridad" in todas and "Diplomado en Calidad" in todas
    borradores = coord.get("/panel/convocatorias", params={"estado_oferta": "borrador"}).text
    assert "Diplomado en Calidad" in borradores and "Diplomado en Ciberseguridad</td>" not in borradores
    assert coord.get("/panel/convocatorias", params={"programa": "abc", "estado_oferta": "otro"}).status_code == 200


def test_asignar_y_quitar_desde_la_pantalla(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = enviar(coord, "/panel/asignaciones/20", {"usuario": str(panel.ana_id)})
    assert "Asignación guardada." in coord.get(respuesta.headers["location"]).text
    assert (panel.ana_id, 20) in panel.base.estado.asignaciones
    enviar(coord, f"/panel/asignaciones/20/quitar/{panel.ana_id}", {})
    assert (panel.ana_id, 20) not in panel.base.estado.asignaciones


def test_el_menu_muestra_convocatorias_y_asignaciones_segun_el_rol(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo").get("/panel/inicio").text
    ana = ingresar(panel, "ana@ucb.edu.bo").get("/panel/inicio").text
    admin = ingresar(panel, "admin@ucb.edu.bo").get("/panel/inicio").text
    assert 'href="/panel/convocatorias"' in coord and 'href="/panel/asignaciones"' in coord
    assert 'href="/panel/convocatorias"' in ana and 'href="/panel/asignaciones"' not in ana
    assert 'href="/panel/convocatorias"' not in admin


# --- Matriz de seguridad ------------------------------------------------------------------------------

LECTURAS = ["/panel/convocatorias", "/panel/convocatorias/nueva", "/panel/convocatorias/{v5}",
            "/panel/programas/nuevo", "/panel/asignaciones"]
ESCRITURAS = ["/panel/convocatorias", "/panel/convocatorias/{v5}", "/panel/convocatorias/{v5}/estado",
              "/panel/convocatorias/{v5}/duplicar", "/panel/convocatorias/{v5}/eliminar", "/panel/programas",
              "/panel/asignaciones/10", "/panel/asignaciones/10/quitar/{ana}"]


def ruta(plantilla: str, panel) -> str:
    return plantilla.format(v5=panel.v5, ana=panel.ana_id)


def datos_de_negocio(panel) -> str:
    e = panel.base.estado
    return repr((e.convocatorias, e.programas, e.nombres_programa, e.asignaciones))


@pytest.mark.parametrize("plantilla", LECTURAS)
def test_sin_sesion_lleva_al_ingreso(panel, plantilla):
    respuesta = TestClient(panel.aplicacion(), follow_redirects=False).get(ruta(plantilla, panel))
    assert respuesta.headers["location"] == "/panel/ingresar"


@pytest.mark.parametrize("plantilla", ESCRITURAS)
def test_sin_token_csrf_no_se_modifica_nada(panel, plantilla):
    cliente = ingresar(panel, "coord@ucb.edu.bo")
    antes = datos_de_negocio(panel)
    respuesta = cliente.post(ruta(plantilla, panel), data={"destino": "cancelada", "revision": "1"})
    assert respuesta.status_code == 403 and datos_de_negocio(panel) == antes


@pytest.mark.parametrize("plantilla", LECTURAS)
def test_el_administrador_no_entra(panel, plantilla):
    assert ingresar(panel, "admin@ucb.edu.bo").get(ruta(plantilla, panel)).status_code == 403


@pytest.mark.parametrize("plantilla", ESCRITURAS)
def test_el_administrador_no_modifica_nada(panel, plantilla):
    cliente = ingresar(panel, "admin@ucb.edu.bo")
    antes = datos_de_negocio(panel)
    respuesta = enviar(cliente, ruta(plantilla, panel),
                       formulario(COMPLETA, revision="1", destino="cancelada", programa="10", nombre="X",
                                  tipo="1", lugar="1:", usuario=str(panel.ana_id)))
    assert respuesta.status_code == 403 and datos_de_negocio(panel) == antes


def test_la_responsable_no_gestiona_asignaciones(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    assert ana.get("/panel/asignaciones").status_code == 403
    assert enviar(ana, "/panel/asignaciones/10", {"usuario": str(panel.beto_id)}).status_code == 403


@pytest.mark.parametrize("plantilla", ["/panel/convocatorias/{ajena}", "/panel/convocatorias/{ajena}/estado",
                                       "/panel/convocatorias/{ajena}/duplicar", "/panel/convocatorias/{ajena}/eliminar"])
def test_fuera_de_su_alcance_se_responde_404(panel, plantilla):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    url = plantilla.format(ajena=panel.ajena)
    antes = datos_de_negocio(panel)
    respuesta = ana.get(url) if url.endswith(str(panel.ajena)) else enviar(ana, url, {"destino": "programada",
                                                                                         "revision": "1"})
    assert respuesta.status_code == 404 and datos_de_negocio(panel) == antes


@pytest.mark.parametrize("plantilla", LECTURAS)
def test_con_permiso_cada_pagina_responde(panel, plantilla):
    assert ingresar(panel, "coord@ucb.edu.bo").get(ruta(plantilla, panel)).status_code == 200


# --- Confirmación de los cambios de estado ------------------------------------------------------------


def test_cada_cambio_de_estado_pide_confirmacion_y_explica_el_efecto_en_el_chat(panel):
    pagina = ingresar(panel, "ana@ucb.edu.bo").get(f"/panel/convocatorias/{panel.v5}").text
    # El botón visible solo abre el diálogo; el envío está dentro del diálogo, con la revisión.
    assert 'data-abrir-dialogo="estado-en_curso"' in pagina
    assert '<dialog id="estado-en_curso"' in pagina
    assert "ya no se pueden volver a abrir las inscripciones" in pagina
    assert 'name="destino" value="en_curso"' in pagina and 'name="revision" value="1"' in pagina


def test_un_destino_con_datos_faltantes_no_ofrece_confirmar(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    v6_url = enviar(ana, f"/panel/convocatorias/{panel.v5}/duplicar", {}).headers["location"]
    pagina = ana.get(v6_url).text
    assert '<dialog id="estado-inscripciones_abiertas"' not in pagina
    assert '<dialog id="estado-programada"' in pagina  # este sí está completo
    assert "Falta: la fecha de inicio, la fecha de conclusión." in pagina
