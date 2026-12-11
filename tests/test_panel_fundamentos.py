"""Etapa 0 del panel: entrada, cabeceras de seguridad, CSRF, errores y componentes.

Usa una aplicación mínima con solo el panel instalado: no necesita PostgreSQL ni
Ollama. Las rutas /prueba-* existen solo aquí, para provocar cada error.
"""

import re

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.adaptadores.entrada.panel import CARPETA_ESTATICOS
from app.adaptadores.entrada.panel.seguridad import CABECERAS
from app.adaptadores.entrada.panel.sesion import CookiesDelPanel, ProteccionCsrf
from app.adaptadores.entrada.panel.vistas import Vistas
from app.dominio.errores import (
    ConflictoDeRevision,
    NoEncontrado,
    PermisoDenegado,
    ReglaIncumplida,
)
from tests.dobles_panel import crear_panel

ERRORES = {
    "regla": (ReglaIncumplida("La fecha de fin es anterior a la de inicio."), 422),
    "permiso": (PermisoDenegado("Tu rol no puede editar convocatorias."), 403),
    "no-encontrado": (NoEncontrado("La convocatoria no existe."), 404),
    "conflicto": (ConflictoDeRevision(), 409),
}


def crear_aplicacion(cookies_seguras: bool = False) -> FastAPI:
    aplicacion = crear_panel().aplicacion(cookies_seguras)
    csrf = ProteccionCsrf(CookiesDelPanel(cookies_seguras))

    @aplicacion.get("/panel/prueba-error/{nombre}")
    def provocar(nombre: str):
        raise ERRORES[nombre][0]

    @aplicacion.post("/panel/prueba-guardar", dependencies=[Depends(csrf.exigir)])
    def guardar():
        return {"guardado": True}

    @aplicacion.get("/fuera-del-panel")
    def fuera():
        return {"ok": True}

    return aplicacion


@pytest.fixture
def cliente() -> TestClient:
    return TestClient(crear_aplicacion(), follow_redirects=False)


def token_de(html: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


# --- Entrada ------------------------------------------------------------------------


def test_panel_sin_sesion_lleva_al_formulario_de_ingreso(cliente):
    respuesta = cliente.get("/panel")
    assert respuesta.status_code == 303
    assert respuesta.headers["location"] == "/panel/ingresar"


def test_el_formulario_de_ingreso_tiene_correo_contrasena_y_token(cliente):
    respuesta = cliente.get("/panel/ingresar")
    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"].startswith("text/html")
    html = respuesta.text
    assert 'name="correo"' in html and 'type="email"' in html
    assert 'name="contrasena"' in html and 'type="password"' in html
    assert len(token_de(html)) >= 32


def test_la_pagina_no_carga_nada_de_otros_sitios(cliente):
    html = cliente.get("/panel/ingresar").text
    externos = re.findall(r'(?:src|href)="(https?:)?//', html)
    assert externos == []
    for archivo in ("bootstrap.min.css", "htmx.min.js", "panel.css", "panel.js"):
        assert f'"/panel/estaticos/{archivo}"' in html


@pytest.mark.parametrize("archivo", ["bootstrap.min.css", "htmx.min.js", "panel.css", "panel.js"])
def test_los_estaticos_se_sirven_desde_el_servidor(cliente, archivo):
    respuesta = cliente.get(f"/panel/estaticos/{archivo}")
    assert respuesta.status_code == 200
    assert respuesta.content == (CARPETA_ESTATICOS / archivo).read_bytes()


# --- Cabeceras de seguridad ------------------------------------------------------------


@pytest.mark.parametrize("ruta", ["/panel/ingresar", "/panel/no-existe", "/panel/estaticos/panel.js"])
def test_toda_respuesta_del_panel_lleva_las_cabeceras(cliente, ruta):
    respuesta = cliente.get(ruta)
    for nombre, valor in CABECERAS.items():
        assert respuesta.headers.get(nombre) == valor, nombre


def test_la_politica_de_contenido_no_permite_scripts_en_linea_ni_externos():
    politica = CABECERAS["Content-Security-Policy"]
    assert "script-src 'self'" in politica
    assert "unsafe-inline" not in politica and "unsafe-eval" not in politica
    assert "frame-ancestors 'none'" in politica


def test_las_paginas_no_se_guardan_en_cache_pero_los_estaticos_si(cliente):
    assert cliente.get("/panel/ingresar").headers["cache-control"] == "no-store"
    assert "no-store" not in cliente.get("/panel/estaticos/panel.css").headers.get("cache-control", "")


def test_las_rutas_del_chat_no_cambian(cliente):
    respuesta = cliente.get("/fuera-del-panel")
    assert "Content-Security-Policy" not in respuesta.headers
    assert cliente.get("/no-existe").json() == {"detail": "Not Found"}


def test_las_plantillas_no_tienen_scripts_ni_estilos_en_linea():
    carpeta = CARPETA_ESTATICOS.parent / "plantillas"
    for plantilla in carpeta.rglob("*.html"):
        texto = plantilla.read_text(encoding="utf-8")
        assert not re.search(r"<script(?![^>]*\bsrc=)", texto), plantilla.name
        assert "<style" not in texto and "style=" not in texto, plantilla.name
        assert not re.search(r"\son[a-z]+=", texto), plantilla.name  # onclick=, onload=…


# --- Cookies y CSRF --------------------------------------------------------------------


def test_la_cookie_csrf_es_httponly_y_samesite_strict(cliente):
    cookie = cliente.get("/panel/ingresar").headers["set-cookie"]
    assert cookie.startswith("panel_csrf=")
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/" in cookie


def test_con_https_la_cookie_es_secure_y_lleva_el_prefijo_host():
    cliente = TestClient(crear_aplicacion(cookies_seguras=True), base_url="https://testserver")
    cookie = cliente.get("/panel/ingresar").headers["set-cookie"]
    assert cookie.startswith("__Host-panel_csrf=") and "Secure" in cookie


def test_el_token_se_mantiene_entre_paginas(cliente):
    primero = token_de(cliente.get("/panel/ingresar").text)
    segundo = token_de(cliente.get("/panel/ingresar").text)
    assert primero == segundo
    assert "set-cookie" not in cliente.get("/panel/ingresar").headers


def test_guardar_sin_token_se_rechaza(cliente):
    cliente.get("/panel/ingresar")  # el navegador ya tiene la cookie
    respuesta = cliente.post("/panel/prueba-guardar", data={})
    assert respuesta.status_code == 403
    assert "Recarga la página" in respuesta.text


def test_guardar_con_un_token_distinto_se_rechaza(cliente):
    cliente.get("/panel/ingresar")
    respuesta = cliente.post("/panel/prueba-guardar", data={"csrf": "x" * 43})
    assert respuesta.status_code == 403


def test_guardar_sin_cookie_se_rechaza_aunque_traiga_un_token(cliente):
    token = token_de(cliente.get("/panel/ingresar").text)
    cliente.cookies.clear()  # una página de otro sitio no envía la cookie (SameSite=Strict)
    assert cliente.post("/panel/prueba-guardar", data={"csrf": token}).status_code == 403


def test_guardar_con_el_token_del_formulario_funciona(cliente):
    token = token_de(cliente.get("/panel/ingresar").text)
    respuesta = cliente.post("/panel/prueba-guardar", data={"csrf": token})
    assert respuesta.status_code == 200


def test_guardar_con_el_token_en_la_cabecera_de_htmx_funciona(cliente):
    token = token_de(cliente.get("/panel/ingresar").text)
    respuesta = cliente.post("/panel/prueba-guardar", headers={"X-CSRF-Token": token})
    assert respuesta.status_code == 200


def test_el_formulario_de_ingreso_exige_el_token(cliente):
    token = token_de(cliente.get("/panel/ingresar").text)
    assert cliente.post("/panel/ingresar", data={"correo": "a@ucb.edu.bo"}).status_code == 403
    respuesta = cliente.post("/panel/ingresar", data={"csrf": token, "correo": "a@ucb.edu.bo"})
    assert respuesta.status_code == 401  # pasó el control CSRF; el correo no tiene cuenta
    assert "no son correctos" in respuesta.text


# --- Traducción de errores de dominio ----------------------------------------------------


@pytest.mark.parametrize("nombre", ERRORES)
def test_cada_error_de_dominio_da_su_codigo_y_su_mensaje(cliente, nombre):
    error, codigo = ERRORES[nombre]
    respuesta = cliente.get(f"/panel/prueba-error/{nombre}")
    assert respuesta.status_code == codigo
    assert error.mensaje in respuesta.text
    assert "<html" in respuesta.text  # página completa, con el menú y la zona de avisos


@pytest.mark.parametrize("nombre", ERRORES)
def test_con_htmx_el_error_llega_como_aviso_en_la_zona_de_mensajes(cliente, nombre):
    error, codigo = ERRORES[nombre]
    respuesta = cliente.get(f"/panel/prueba-error/{nombre}", headers={"HX-Request": "true"})
    assert respuesta.status_code == codigo
    assert respuesta.headers["HX-Retarget"] == "#mensajes"
    assert "<html" not in respuesta.text
    assert 'role="alert"' in respuesta.text and error.mensaje in respuesta.text


def test_una_pagina_inexistente_del_panel_se_explica_en_espanol(cliente):
    respuesta = cliente.get("/panel/no-existe")
    assert respuesta.status_code == 404
    assert "La página que buscas no existe." in respuesta.text


def test_el_conflicto_explica_que_hay_que_recargar():
    assert "Recarga la página" in ConflictoDeRevision().mensaje


# --- Componentes de plantilla --------------------------------------------------------------


@pytest.fixture
def entorno():
    return Vistas(ProteccionCsrf(CookiesDelPanel(False))).plantillas.env


def test_los_datos_se_muestran_escapados_nunca_como_html(entorno):
    plantilla = entorno.from_string(
        '{% from "componentes/tabla.html" import tabla %}{{ tabla([("nombre", "Nombre")], filas) }}'
    )
    html = plantilla.render(filas=[{"nombre": "<script>alert(1)</script>"}])
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_la_tabla_vacia_lo_dice(entorno):
    plantilla = entorno.from_string(
        '{% from "componentes/tabla.html" import tabla %}'
        '{{ tabla([("nombre", "Nombre")], [], vacio="Sin docentes.") }}'
    )
    assert "Sin docentes." in plantilla.render()


def test_la_tabla_agrega_la_columna_de_acciones(entorno):
    plantilla = entorno.from_string(
        '{% from "componentes/tabla.html" import tabla %}'
        '{% call(fila) tabla([("nombre", "Nombre")], filas) %}<a href="/x/{{ fila.id }}">Editar</a>{% endcall %}'
    )
    html = plantilla.render(filas=[{"id": 7, "nombre": "Ana"}])
    assert '<a href="/x/7">Editar</a>' in html and "Acciones" in html


def test_el_campo_muestra_su_error_junto_a_el(entorno):
    plantilla = entorno.from_string(
        '{% from "componentes/formulario.html" import campo %}'
        '{{ campo("fin", "Fecha de fin", tipo="date", error="Debe ser posterior al inicio.") }}'
    )
    html = plantilla.render()
    assert "is-invalid" in html and "Debe ser posterior al inicio." in html


def test_el_dialogo_de_confirmacion_lleva_el_token_y_un_boton_para_cancelar(entorno):
    plantilla = entorno.from_string(
        '{% from "componentes/dialogo.html" import confirmar %}'
        '{{ confirmar("borrar-7", "Eliminar convocatoria", "Se borrará la V6.", "/panel/x/7/eliminar", "t" * 43) }}'
    )
    html = plantilla.render()
    assert '<dialog id="borrar-7"' in html
    assert 'name="csrf" value="' + "t" * 43 in html
    assert "data-cerrar-dialogo" in html and 'action="/panel/x/7/eliminar"' in html
