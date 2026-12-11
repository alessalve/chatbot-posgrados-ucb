"""Rutas de inscripción, titulación, perfiles y contactos, con su matriz de seguridad."""

import pytest
from fastapi.testclient import TestClient

from tests.dobles_panel import crear_panel

CLAVE = "caballo correcto batería grapa"


@pytest.fixture
def panel():
    p = crear_panel()
    b = p.base
    p.coord_id = b.agregar_usuario("Coord", "coord@ucb.edu.bo", "coordinador", contrasena=CLAVE)
    p.ana_id = b.agregar_usuario("Ana", "ana@ucb.edu.bo", "responsable_academico", contrasena=CLAVE)
    b.agregar_usuario("Admin", "admin@ucb.edu.bo", "administrador", contrasena=CLAVE)
    b.estado.departamentos[1]["coordinador"] = p.coord_id
    b.estado.carreras[1]["responsable"] = p.ana_id
    p.formulario = p.agregar_paso(3, "Completa el formulario: {formulario}")
    p.agregar_paso(5, "Paga el pago inicial: {planes}")
    p.cita = p.agregar_paso_titulacion(2, "Agenda la cita con {director}.")
    p.identidad = p.agregar_requisito("Documento de identidad", indispensable=True)
    p.contacto = p.agregar_contacto("Registros Académicos")
    return p


def ingresar(panel, correo: str) -> TestClient:
    cliente = TestClient(panel.aplicacion(), follow_redirects=False)
    cliente.get("/panel/ingresar")
    respuesta = cliente.post("/panel/ingresar", data={"correo": correo, "contrasena": CLAVE,
                                                      "csrf": cliente.cookies["panel_csrf"]})
    assert respuesta.status_code == 303
    return cliente


def enviar(cliente: TestClient, ruta: str, datos: dict[str, str]):
    return cliente.post(ruta, data={**datos, "csrf": cliente.cookies["panel_csrf"]})


def seguir(cliente: TestClient, respuesta) -> str:
    assert respuesta.status_code == 303, respuesta.text
    return cliente.get(respuesta.headers["location"]).text


# --- Pasos y requisitos de inscripción -------------------------------------------------------------


def test_la_pagina_muestra_los_generales_y_avisa_si_un_tipo_los_usa(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    generales = coord.get("/panel/inscripcion").text
    assert "Completa el formulario: {formulario}" in generales and "Documento de identidad" in generales
    diplomado = coord.get("/panel/inscripcion?tipo=1").text
    assert "Diplomado no tiene pasos propios: el chat publica los de «Todos los tipos de programa»" in diplomado


def test_agregar_un_paso_a_un_tipo_y_volver_a_su_pagina(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    formulario = coord.get("/panel/inscripcion/pasos/nuevo?tipo=1").text
    assert 'name="tipo" value="1"' in formulario and 'value="1"' in formulario  # sugiere el n.º 1
    respuesta = enviar(coord, "/panel/inscripcion/pasos", {"tipo": "1", "orden": "1", "instruccion": "Escribe."})
    assert respuesta.headers["location"] == "/panel/inscripcion?tipo=1"
    assert "Paso agregado. El chat ya lo publica." in coord.get(respuesta.headers["location"]).text


def test_un_paso_nuevo_en_los_generales_sugiere_el_numero_siguiente(panel):
    assert 'value="6"' in ingresar(panel, "coord@ucb.edu.bo").get("/panel/inscripcion/pasos/nuevo").text


def test_un_marcador_desconocido_vuelve_con_el_mensaje_y_lo_escrito(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = enviar(coord, "/panel/inscripcion/pasos", {"tipo": "", "orden": "7", "instruccion": "Agenda: {agenda}"})
    assert respuesta.status_code == 422
    assert "El chat no sabe completar «{agenda}»" in respuesta.text and "Agenda: {agenda}" in respuesta.text


def test_editar_y_eliminar_un_paso(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    url = f"/panel/inscripcion/pasos/{panel.formulario}"
    assert "Completa el formulario: {formulario}" in coord.get(url).text
    repetido = enviar(coord, url, {"orden": "5", "instruccion": "Otro"})
    assert repetido.status_code == 422 and "Ya hay un paso con el número 5" in repetido.text
    assert "Cambios guardados." in seguir(coord, enviar(coord, url, {"orden": "4", "instruccion": "Llena: {formulario}"}))
    assert "Se eliminó el paso." in seguir(coord, enviar(coord, url + "/eliminar", {}))
    assert panel.formulario not in panel.base.estado.pasos_inscripcion


def test_un_requisito_indispensable_con_plazo_vuelve_con_el_mensaje(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = enviar(coord, "/panel/inscripcion/requisitos", {"tipo": "", "documento": "Título", "detalle": "",
                                                                "plazo_entrega": "una semana", "indispensable": "si"})
    assert respuesta.status_code == 422 and "no lleva plazo" in respuesta.text and 'value="Título"' in respuesta.text


def test_agregar_editar_y_eliminar_un_requisito(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = enviar(coord, "/panel/inscripcion/requisitos", {"tipo": "2", "documento": "Carta de motivos",
                                                                "detalle": "", "plazo_entrega": "hasta el inicio"})
    assert "Requisito agregado." in seguir(coord, respuesta)
    [(nuevo, datos)] = [(i, r) for i, r in panel.base.estado.requisitos.items() if r["tipo"] == 2]
    assert (datos["datos"].plazo_entrega, datos["datos"].indispensable) == ("hasta el inicio", False)
    url = f"/panel/inscripcion/requisitos/{nuevo}"
    editado = enviar(coord, url, {"documento": "Carta de motivos", "indispensable": "si"})
    assert editado.headers["location"] == "/panel/inscripcion?tipo=2"
    assert panel.base.estado.requisitos[nuevo]["datos"].indispensable
    assert "Se eliminó el requisito." in seguir(coord, enviar(coord, url + "/eliminar", {}))


# --- Titulación ---------------------------------------------------------------------------------------


def test_la_titulacion_muestra_el_recorrido_y_avisa_si_una_carrera_no_tiene_pasos(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    sistemas = coord.get("/panel/titulacion").text
    assert "Así lo publica el chat a quien se titula con un diplomado de Ingeniería de Sistemas" in sistemas
    assert sistemas.index("Agenda la cita con {director}.") < sistemas.index("Completa el formulario")
    industrial = coord.get("/panel/titulacion?carrera=2").text
    assert "Ingeniería Industrial no tiene pasos de titulación: el chat no ofrece la titulación" in industrial


def test_agregar_editar_y_eliminar_un_paso_de_titulacion(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = enviar(coord, "/panel/titulacion/pasos", {"carrera": "2", "orden": "1",
                                                          "instruccion": "Consulta con {responsable}."})
    assert respuesta.headers["location"] == "/panel/titulacion?carrera=2"
    url = f"/panel/titulacion/pasos/{panel.cita}"
    rechazado = enviar(coord, url, {"orden": "2", "instruccion": "Llena {formulario}"})
    assert rechazado.status_code == 422 and "«{formulario}»" in rechazado.text
    assert "Cambios guardados." in seguir(coord, enviar(coord, url, {"orden": "2", "instruccion": "Cita: {director}."}))
    assert "Se eliminó el paso." in seguir(coord, enviar(coord, url + "/eliminar", {}))


# --- Perfiles ------------------------------------------------------------------------------------------


def test_registrar_mover_y_desactivar_un_perfil(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    pagina = seguir(coord, enviar(coord, "/panel/perfiles", {"nombre": "Becario", "descripcion": "Con beca."}))
    assert "Perfil registrado. El chat ya lo ofrece al final de la lista." in pagina
    [nuevo] = [i for i, p in panel.base.estado.perfiles.items() if p["codigo"] == "becario"]
    enviar(coord, f"/panel/perfiles/{nuevo}/subir", {})
    assert panel.base.estado.perfiles[nuevo]["orden"] == 3
    aviso = seguir(coord, enviar(coord, f"/panel/perfiles/{nuevo}/activar", {"activo": ""}))
    assert "«Becario» está desactivado: el chat ya no lo ofrece" in aviso
    assert "«Becario» está activo" in seguir(coord, enviar(coord, f"/panel/perfiles/{nuevo}/activar", {"activo": "si"}))


def test_no_se_desactiva_el_ultimo_perfil_activo(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    enviar(coord, "/panel/perfiles/2/activar", {"activo": ""})
    pagina = seguir(coord, enviar(coord, "/panel/perfiles/1/activar", {"activo": ""}))
    assert "Debe quedar al menos un perfil activo" in pagina and panel.base.estado.perfiles[1]["activo"]


def test_renombrar_un_perfil_con_un_nombre_repetido_vuelve_con_el_mensaje(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = enviar(coord, "/panel/perfiles/2", {"nombre": "Profesional externo", "descripcion": "Egresado."})
    assert respuesta.status_code == 422 and "Ya hay un perfil con ese nombre." in respuesta.text
    assert "Cambios guardados." in seguir(coord, enviar(coord, "/panel/perfiles/2",
                                                        {"nombre": "Exalumno UCB", "descripcion": "Egresado."}))
    assert panel.base.estado.perfiles[2]["codigo"] == "alumni"


# --- Contactos -----------------------------------------------------------------------------------------


def test_registrar_editar_y_eliminar_un_contacto(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    sin_medio = enviar(coord, "/panel/contactos", {"tema": "2", "nombre": "Caja", "cargo": "", "correo": "",
                                                   "telefono": ""})
    assert sin_medio.status_code == 422 and "al menos un correo o un teléfono" in sin_medio.text
    pagina = seguir(coord, enviar(coord, "/panel/contactos", {"tema": "2", "nombre": "Caja", "telefono": "7000 0099"}))
    assert "Contacto registrado." in pagina and "+59170000099" in pagina
    [nuevo] = [i for i, c in panel.base.estado.contactos.items() if c.nombre == "Caja"]
    enviar(coord, f"/panel/contactos/{nuevo}", {"tema": "1", "nombre": "Caja", "correo": "caja@ucb.edu.bo"})
    assert panel.base.estado.contactos[nuevo].tipo_id == 1
    assert "Se eliminó el contacto «Caja»." in seguir(coord, enviar(coord, f"/panel/contactos/{nuevo}/eliminar", {}))


# --- Matriz de seguridad --------------------------------------------------------------------------------

LECTURAS = ["/panel/inscripcion", "/panel/inscripcion?tipo=1", "/panel/inscripcion/pasos/nuevo",
            "/panel/inscripcion/pasos/{formulario}", "/panel/inscripcion/requisitos/nuevo",
            "/panel/inscripcion/requisitos/{identidad}", "/panel/titulacion", "/panel/titulacion/pasos/nuevo?carrera=1",
            "/panel/titulacion/pasos/{cita}", "/panel/perfiles", "/panel/perfiles/nuevo", "/panel/perfiles/2",
            "/panel/contactos", "/panel/contactos/nuevo", "/panel/contactos/{contacto}"]
ESCRITURAS = ["/panel/inscripcion/pasos", "/panel/inscripcion/pasos/{formulario}",
              "/panel/inscripcion/pasos/{formulario}/eliminar", "/panel/inscripcion/requisitos",
              "/panel/inscripcion/requisitos/{identidad}", "/panel/inscripcion/requisitos/{identidad}/eliminar",
              "/panel/titulacion/pasos", "/panel/titulacion/pasos/{cita}", "/panel/titulacion/pasos/{cita}/eliminar",
              "/panel/perfiles", "/panel/perfiles/2", "/panel/perfiles/2/subir", "/panel/perfiles/2/bajar",
              "/panel/perfiles/2/activar", "/panel/contactos", "/panel/contactos/{contacto}",
              "/panel/contactos/{contacto}/eliminar"]
DATOS = {"tipo": "", "carrera": "1", "orden": "9", "instruccion": "Algo.", "documento": "Otro", "nombre": "Otro",
         "descripcion": "Otro.", "tema": "1", "correo": "otro@ucb.edu.bo", "activo": ""}


def ruta(plantilla: str, panel) -> str:
    return plantilla.format(formulario=panel.formulario, identidad=panel.identidad, cita=panel.cita,
                            contacto=panel.contacto)


def datos_de_negocio(panel) -> str:
    e = panel.base.estado
    return repr((e.pasos_inscripcion, e.pasos_titulacion, e.requisitos, e.perfiles, e.contactos))


@pytest.mark.parametrize("plantilla", LECTURAS)
def test_sin_sesion_lleva_al_ingreso(panel, plantilla):
    respuesta = TestClient(panel.aplicacion(), follow_redirects=False).get(ruta(plantilla, panel))
    assert respuesta.headers["location"] == "/panel/ingresar"


@pytest.mark.parametrize("plantilla", ESCRITURAS)
def test_sin_token_csrf_no_se_modifica_nada(panel, plantilla):
    cliente = ingresar(panel, "coord@ucb.edu.bo")
    antes = datos_de_negocio(panel)
    assert cliente.post(ruta(plantilla, panel), data=DATOS).status_code == 403
    assert datos_de_negocio(panel) == antes


@pytest.mark.parametrize("correo", ["ana@ucb.edu.bo", "admin@ucb.edu.bo"])
@pytest.mark.parametrize("plantilla", LECTURAS)
def test_solo_el_coordinador_entra(panel, correo, plantilla):
    assert ingresar(panel, correo).get(ruta(plantilla, panel)).status_code == 403


@pytest.mark.parametrize("correo", ["ana@ucb.edu.bo", "admin@ucb.edu.bo"])
@pytest.mark.parametrize("plantilla", ESCRITURAS)
def test_solo_el_coordinador_modifica(panel, correo, plantilla):
    cliente = ingresar(panel, correo)
    antes = datos_de_negocio(panel)
    assert enviar(cliente, ruta(plantilla, panel), DATOS).status_code == 403
    assert datos_de_negocio(panel) == antes


@pytest.mark.parametrize("url", ["/panel/inscripcion?tipo=99", "/panel/inscripcion/pasos/999999",
                                 "/panel/inscripcion/requisitos/999999", "/panel/titulacion?carrera=99",
                                 "/panel/titulacion/pasos/999999", "/panel/titulacion/pasos/nuevo?carrera=99",
                                 "/panel/perfiles/999", "/panel/contactos/999999", "/panel/contactos/abc"])
def test_lo_que_no_existe_responde_404(panel, url):
    assert ingresar(panel, "coord@ucb.edu.bo").get(url).status_code == 404


@pytest.mark.parametrize("plantilla", LECTURAS)
def test_con_permiso_cada_pagina_responde(panel, plantilla):
    assert ingresar(panel, "coord@ucb.edu.bo").get(ruta(plantilla, panel)).status_code == 200


def test_el_menu_del_coordinador_lleva_a_las_secciones_nuevas(panel):
    inicio = ingresar(panel, "coord@ucb.edu.bo").get("/panel/inicio").text
    for url in ("/panel/inscripcion", "/panel/titulacion", "/panel/perfiles", "/panel/contactos"):
        assert f'href="{url}"' in inicio
    assert 'href="/panel/perfiles"' not in ingresar(panel, "ana@ucb.edu.bo").get("/panel/inicio").text
