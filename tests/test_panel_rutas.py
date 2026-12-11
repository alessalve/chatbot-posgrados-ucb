"""Rutas del panel (HTTP), incluida la matriz de seguridad.

Matriz: cada ruta protegida se prueba sin sesión, con sesión vencida, con sesión pero
sin permiso y con permiso. Las que modifican algo, además, sin token CSRF.
"""

import re

import pytest
from fastapi.testclient import TestClient

from tests.dobles_panel import crear_panel

CLAVE = "caballo correcto batería grapa"


@pytest.fixture
def panel():
    p = crear_panel()
    p.admin_id = p.base.agregar_usuario("Admin", "admin@ucb.edu.bo", "administrador", contrasena=CLAVE)
    p.ana_id = p.base.agregar_usuario("Ana", "ana@ucb.edu.bo", "responsable_academico", contrasena=CLAVE)
    p.base.estado.carreras[1]["responsable"] = p.ana_id
    return p


def cliente_de(panel) -> TestClient:
    return TestClient(panel.aplicacion(), follow_redirects=False)


def csrf(cliente: TestClient) -> str:
    """Abre el formulario de ingreso para recibir la cookie CSRF y la devuelve."""
    cliente.get("/panel/ingresar")
    return cliente.cookies["panel_csrf"]


def ingresar(panel, correo: str) -> TestClient:
    cliente = cliente_de(panel)
    respuesta = cliente.post("/panel/ingresar", data={"correo": correo, "contrasena": CLAVE, "csrf": csrf(cliente)})
    assert respuesta.status_code == 303, respuesta.text
    return cliente


# --- Ingreso y salida ---------------------------------------------------------------------------


def test_ingresar_fija_la_sesion_renueva_el_csrf_y_lleva_al_inicio(panel):
    cliente = cliente_de(panel)
    anterior = csrf(cliente)
    respuesta = cliente.post("/panel/ingresar", data={"correo": "admin@ucb.edu.bo", "contrasena": CLAVE,
                                                      "csrf": anterior})
    assert respuesta.headers["location"] == "/panel/inicio"
    cookies = respuesta.headers.get_list("set-cookie")
    sesion = next(c for c in cookies if c.startswith("panel_sesion="))
    assert "HttpOnly" in sesion and "SameSite=strict" in sesion
    assert cliente.cookies["panel_csrf"] != anterior
    inicio = cliente.get("/panel/inicio")
    assert inicio.status_code == 200 and "Hola, Admin" in inicio.text and "Usuarios" in inicio.text


def test_credenciales_incorrectas_dan_401_y_conservan_el_correo(panel):
    cliente = cliente_de(panel)
    respuesta = cliente.post("/panel/ingresar", data={"correo": "admin@ucb.edu.bo", "contrasena": "mal",
                                                      "csrf": csrf(cliente)})
    assert respuesta.status_code == 401
    assert "no son correctos" in respuesta.text and 'value="admin@ucb.edu.bo"' in respuesta.text
    assert "panel_sesion" not in cliente.cookies


def test_el_sexto_intento_da_429(panel):
    cliente = cliente_de(panel)
    token = csrf(cliente)
    for _ in range(5):
        cliente.post("/panel/ingresar", data={"correo": "admin@ucb.edu.bo", "contrasena": "mal", "csrf": token})
    respuesta = cliente.post("/panel/ingresar", data={"correo": "admin@ucb.edu.bo", "contrasena": CLAVE,
                                                      "csrf": token})
    assert respuesta.status_code == 429 and "15 minutos" in respuesta.text


def test_panel_lleva_al_inicio_si_ya_ingreso(panel):
    assert ingresar(panel, "admin@ucb.edu.bo").get("/panel").headers["location"] == "/panel/inicio"


def test_salir_cierra_la_sesion_en_el_servidor(panel):
    cliente = ingresar(panel, "admin@ucb.edu.bo")
    token_sesion = cliente.cookies["panel_sesion"]
    respuesta = cliente.post("/panel/salir", data={"csrf": cliente.cookies["panel_csrf"]})
    assert respuesta.headers["location"] == "/panel/ingresar"
    # Aunque alguien hubiera copiado la cookie, ya no sirve: la sesión se revocó en la base.
    otro = cliente_de(panel)
    otro.cookies.set("panel_sesion", token_sesion)
    assert otro.get("/panel/inicio").headers["location"] == "/panel/ingresar"
    aviso = cliente.get("/panel/ingresar")
    assert "Cerraste tu sesión." in aviso.text


def test_el_aviso_se_muestra_una_sola_vez(panel):
    cliente = ingresar(panel, "admin@ucb.edu.bo")
    cliente.post("/panel/salir", data={"csrf": cliente.cookies["panel_csrf"]})
    assert "Cerraste tu sesión." in cliente.get("/panel/ingresar").text
    assert "Cerraste tu sesión." not in cliente.get("/panel/ingresar").text


# --- Enlaces de activación y restablecimiento ------------------------------------------------------


def test_activar_la_cuenta_desde_el_enlace(panel):
    administrador = ingresar(panel, "admin@ucb.edu.bo")
    administrador.post("/panel/usuarios", data={"nombre": "Luis", "correo": "luis@ucb.edu.bo",
                                                "rol": "responsable_academico", "carrera": "2",
                                                "csrf": administrador.cookies["panel_csrf"]})
    enlace = f"/panel/acceso/{panel.correo.ultimo_token()}"
    luis = cliente_de(panel)
    formulario = luis.get(enlace)
    assert formulario.status_code == 200 and "Activa tu acceso" in formulario.text and "luis@ucb.edu.bo" in formulario.text
    token = luis.cookies["panel_csrf"]
    debil = luis.post(enlace, data={"contrasena": "corta", "repeticion": "corta", "csrf": token})
    assert debil.status_code == 422 and "al menos 12" in debil.text
    listo = luis.post(enlace, data={"contrasena": CLAVE, "repeticion": CLAVE, "csrf": token})
    assert listo.headers["location"] == "/panel/ingresar"
    assert "Tu contraseña quedó guardada" in luis.get("/panel/ingresar").text
    usado = luis.get(enlace)
    assert usado.status_code == 410 and "ya no es válido" in usado.text


def test_un_enlace_inventado_da_410(panel):
    respuesta = cliente_de(panel).get("/panel/acceso/inventado")
    assert respuesta.status_code == 410 and "ya no es válido" in respuesta.text


def test_restablecer_responde_igual_exista_o_no_el_correo(panel):
    respuestas = []
    for correo in ("ana@ucb.edu.bo", "nadie@ucb.edu.bo"):
        cliente = cliente_de(panel)
        respuesta = cliente.post("/panel/restablecer", data={"correo": correo, "csrf": csrf(cliente)})
        respuestas.append((respuesta.status_code, respuesta.headers["location"], cliente.get("/panel/ingresar").text
                           .count("Si el correo tiene una cuenta activa")))
    assert respuestas[0] == respuestas[1] == (303, "/panel/ingresar", 1)
    assert [d for d, _, _ in panel.correo.enviados] == ["ana@ucb.edu.bo"]


# --- Gestión de usuarios por HTTP -----------------------------------------------------------------------


def test_dar_acceso_desde_el_formulario(panel):
    cliente = ingresar(panel, "admin@ucb.edu.bo")
    nuevo = cliente.get("/panel/usuarios/nuevo")
    assert nuevo.status_code == 200 and "Ingeniería de Sistemas · hoy: Ana" in nuevo.text
    respuesta = cliente.post("/panel/usuarios", data={"nombre": "Luis", "correo": "luis@ucb.edu.bo",
                                                      "rol": "responsable_academico", "carrera": "1",
                                                      "csrf": cliente.cookies["panel_csrf"]})
    assert respuesta.headers["location"] == "/panel/usuarios"
    lista = cliente.get("/panel/usuarios").text
    assert "Se dio acceso a Luis." in lista and "Reemplaza a Ana" in lista and "Invitación pendiente" in lista


def test_un_formulario_con_errores_se_vuelve_a_mostrar_con_los_datos(panel):
    cliente = ingresar(panel, "admin@ucb.edu.bo")
    respuesta = cliente.post("/panel/usuarios", data={"nombre": "Luis", "correo": "luis@gmail.com",
                                                      "rol": "responsable_academico", "carrera": "1",
                                                      "csrf": cliente.cookies["panel_csrf"]})
    assert respuesta.status_code == 422 and "institucionales" in respuesta.text
    assert 'value="luis@gmail.com"' in respuesta.text


def test_el_fragmento_de_cargo_cambia_con_el_rol(panel):
    cliente = ingresar(panel, "admin@ucb.edu.bo")
    coordinador = cliente.get("/panel/usuarios/cargo", params={"rol": "coordinador"}, headers={"HX-Request": "true"})
    assert "Departamento que coordina" in coordinador.text and "<html" not in coordinador.text
    administrador = cliente.get("/panel/usuarios/cargo", params={"rol": "administrador"})
    assert "no tiene programas a cargo" in administrador.text


def test_desactivar_por_http_y_la_regla_de_no_desactivarse(panel):
    cliente = ingresar(panel, "admin@ucb.edu.bo")
    token = cliente.cookies["panel_csrf"]
    respuesta = cliente.post(f"/panel/usuarios/{panel.ana_id}/desactivar", data={"csrf": token})
    assert respuesta.headers["location"] == f"/panel/usuarios/{panel.ana_id}"
    assert "quedó desactivada" in cliente.get(respuesta.headers["location"]).text
    propia = cliente.post(f"/panel/usuarios/{panel.admin_id}/desactivar", data={"csrf": token})
    assert "No puedes desactivar tu propia cuenta" in cliente.get(propia.headers["location"]).text


@pytest.mark.parametrize("ruta", ["/panel/usuarios/999", "/panel/usuarios/abc", f"/panel/usuarios/{2**70}"])
def test_una_cuenta_inexistente_o_una_direccion_mal_formada_da_404(panel, ruta):
    respuesta = ingresar(panel, "admin@ucb.edu.bo").get(ruta)
    assert respuesta.status_code == 404 and "<html" in respuesta.text


def test_un_nombre_con_html_se_muestra_como_texto(panel):
    panel.base.estado.usuarios[panel.ana_id]["nombre"] = "<script>alert(1)</script>"
    texto = ingresar(panel, "admin@ucb.edu.bo").get("/panel/usuarios").text
    assert "<script>alert(1)</script>" not in texto and "&lt;script&gt;" in texto


# --- Matriz de seguridad -------------------------------------------------------------------------------

LECTURAS = ["/panel/inicio", "/panel/usuarios", "/panel/usuarios/nuevo", "/panel/usuarios/cargo",
            "/panel/usuarios/{ana}"]
ESCRITURAS = ["/panel/usuarios", "/panel/usuarios/{ana}", "/panel/usuarios/{ana}/invitacion",
              "/panel/usuarios/{ana}/desactivar", "/panel/usuarios/{ana}/reactivar"]
SOLO_ADMINISTRADOR = [r for r in LECTURAS if r != "/panel/inicio"]


def datos_de_negocio(panel) -> str:
    """Todo menos las sesiones (que registran su último uso en cada solicitud)."""
    e = panel.base.estado
    return repr((e.usuarios, e.departamentos, e.carreras, e.asignaciones, e.enlaces))


def con_ids(ruta: str, panel) -> str:
    return ruta.format(ana=panel.ana_id)


@pytest.mark.parametrize("ruta", LECTURAS)
def test_sin_sesion_cada_pagina_lleva_al_ingreso(panel, ruta):
    respuesta = cliente_de(panel).get(con_ids(ruta, panel))
    assert (respuesta.status_code, respuesta.headers["location"]) == (303, "/panel/ingresar")


@pytest.mark.parametrize("ruta", LECTURAS)
def test_sin_sesion_htmx_recibe_hx_redirect(panel, ruta):
    respuesta = cliente_de(panel).get(con_ids(ruta, panel), headers={"HX-Request": "true"})
    assert respuesta.headers["HX-Redirect"] == "/panel/ingresar"


@pytest.mark.parametrize("ruta", ESCRITURAS)
def test_sin_sesion_no_se_modifica_nada(panel, ruta):
    cliente = cliente_de(panel)
    respuesta = cliente.post(con_ids(ruta, panel), data={"csrf": csrf(cliente)})
    assert respuesta.headers["location"] == "/panel/ingresar"


@pytest.mark.parametrize("ruta", LECTURAS)
def test_una_sesion_vencida_lleva_al_ingreso_y_borra_la_cookie(panel, ruta):
    cliente = ingresar(panel, "admin@ucb.edu.bo")
    panel.reloj.avanzar(minutes=30)
    respuesta = cliente.get(con_ids(ruta, panel))
    assert respuesta.headers["location"] == "/panel/ingresar"
    assert any(c.startswith('panel_sesion=""') for c in respuesta.headers.get_list("set-cookie"))


@pytest.mark.parametrize("ruta", SOLO_ADMINISTRADOR)
def test_sin_permiso_se_responde_403(panel, ruta):
    respuesta = ingresar(panel, "ana@ucb.edu.bo").get(con_ids(ruta, panel))
    assert respuesta.status_code == 403 and "Tu rol no permite" in respuesta.text


@pytest.mark.parametrize("ruta", ESCRITURAS)
def test_sin_permiso_no_se_modifica_nada(panel, ruta):
    cliente = ingresar(panel, "ana@ucb.edu.bo")
    antes = datos_de_negocio(panel)
    respuesta = cliente.post(con_ids(ruta, panel), data={"csrf": cliente.cookies["panel_csrf"],
                                                         "nombre": "X", "correo": "x@ucb.edu.bo",
                                                         "rol": "administrador"})
    assert respuesta.status_code == 403
    assert datos_de_negocio(panel) == antes


@pytest.mark.parametrize("ruta", LECTURAS)
def test_con_permiso_cada_pagina_responde(panel, ruta):
    assert ingresar(panel, "admin@ucb.edu.bo").get(con_ids(ruta, panel)).status_code == 200


@pytest.mark.parametrize("ruta", [*ESCRITURAS, "/panel/salir", "/panel/ingresar", "/panel/restablecer",
                                  "/panel/acceso/cualquiera"])
def test_cada_escritura_exige_el_token_csrf(panel, ruta):
    cliente = ingresar(panel, "admin@ucb.edu.bo")
    respuesta = cliente.post(con_ids(ruta, panel), data={"nombre": "X"})
    assert respuesta.status_code == 403 and "La página venció" in respuesta.text


def test_el_menu_solo_muestra_lo_que_el_rol_puede_usar(panel):
    administrador = ingresar(panel, "admin@ucb.edu.bo").get("/panel/inicio").text
    responsable = ingresar(panel, "ana@ucb.edu.bo").get("/panel/inicio").text
    assert re.search(r'href="/panel/usuarios"', administrador)
    assert not re.search(r'href="/panel/usuarios"', responsable)
    assert "Tienes a tu cargo 2 programas" in responsable
