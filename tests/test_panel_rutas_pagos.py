"""Rutas del plan de pago, los medios de pago y los descuentos, con su matriz de seguridad."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.dominio.convocatorias import DatosConvocatoria
from tests.dobles_panel import crear_panel

CLAVE = "caballo correcto batería grapa"
COMPLETA = DatosConvocatoria(
    5, "Cochabamba", modalidad="virtual", fecha_inicio=date(2026, 12, 7), fecha_fin=date(2027, 3, 22),
    horario="Lunes y miércoles de 19:00 a 22:00", objetivo="Formar profesionales.")
PLAN = {"nombre": "Al crédito", "moneda": "BOB", "monto_total": "5.000", "forma": "cuotas",
        "pago_inicial": "1000", "cantidad_cuotas": "5", "monto_cuota": "800,00", "requiere_pago_inicial": "si"}
CUENTA = {"banco": "Banco Unión", "tipo_cuenta": "Caja de ahorro", "numero_cuenta": "1-0099",
          "titular": "Universidad de Prueba", "nit": ""}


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
    p.borrador = p.agregar_convocatoria(10, 6, datos=replace(COMPLETA, numero_version=6))
    p.ajena = p.agregar_convocatoria(20, 4, datos=replace(COMPLETA, numero_version=4), plan=True)
    p.cuenta = p.agregar_cuenta()
    p.contado = p.agregar_descuento("Pago al contado", "8")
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


# --- Plan de pago ---------------------------------------------------------------------------------------


def test_guardar_un_plan_en_cuotas_escrito_al_estilo_boliviano(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    respuesta = enviar(ana, f"/panel/convocatorias/{panel.borrador}/plan", PLAN)
    pagina = ana.get(respuesta.headers["location"]).text
    assert "Plan de pago guardado." in pagina
    assert ("Al crédito: Bs 5.000,00 en total, con un pago inicial de Bs 1.000,00\n  y 5 cuotas de Bs 800,00."
            in pagina)
    plan = panel.base.estado.planes[panel.borrador]
    assert (plan.monto_total, plan.monto_cuota, plan.requiere_pago_inicial) == (Decimal("5000"), Decimal("800"), True)


def test_un_plan_que_no_cuadra_vuelve_con_el_mensaje_y_lo_escrito(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    respuesta = enviar(ana, f"/panel/convocatorias/{panel.borrador}/plan", {**PLAN, "monto_cuota": "700"})
    assert respuesta.status_code == 422
    assert "El total no cuadra: el pago inicial (Bs 1.000,00) más 5 cuotas de Bs 700,00 suman Bs 4.500,00" in respuesta.text
    assert 'value="700"' in respuesta.text and panel.borrador not in panel.base.estado.planes


def test_solo_el_total_ignora_los_campos_de_cuotas(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    enviar(ana, f"/panel/convocatorias/{panel.borrador}/plan", {**PLAN, "forma": "total", "monto_cuota": "1"})
    plan = panel.base.estado.planes[panel.borrador]
    assert (plan.en_cuotas, plan.requiere_pago_inicial) == (False, False)


def test_un_monto_mal_escrito_se_explica(panel):
    respuesta = enviar(ingresar(panel, "ana@ucb.edu.bo"), f"/panel/convocatorias/{panel.borrador}/plan",
                       {**PLAN, "monto_total": "cinco mil"})
    assert respuesta.status_code == 422 and "«Monto total» debe ser un importe" in respuesta.text


def test_eliminar_el_plan_de_una_abierta_se_explica(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    respuesta = enviar(ana, f"/panel/convocatorias/{panel.v5}/plan/eliminar", {})
    assert "necesita su plan de pago" in ana.get(respuesta.headers["location"]).text
    assert panel.v5 in panel.base.estado.planes


def test_la_ficha_lleva_al_plan_y_dice_si_falta(panel):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    assert "Plan de pago\n    (registrado)" in ana.get(f"/panel/convocatorias/{panel.v5}").text
    assert "Plan de pago\n    (falta)" in ana.get(f"/panel/convocatorias/{panel.borrador}").text


# --- Medios de pago y descuentos ------------------------------------------------------------------------------


def test_registrar_y_deshabilitar_una_cuenta(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = enviar(coord, "/panel/medios-pago", CUENTA)
    lista = coord.get(respuesta.headers["location"]).text
    assert "Cuenta registrada." in lista and "Banco Unión · cuenta caja de ahorro N.º 10099" in lista
    nueva = max(panel.base.estado.medios)
    respuesta = enviar(coord, f"/panel/medios-pago/{nueva}/habilitar", {"habilitado": ""})
    assert "el chat ya no la ofrece" in coord.get(respuesta.headers["location"]).text
    assert panel.base.estado.medios[nueva]["habilitado"] is False
    enviar(coord, f"/panel/medios-pago/{nueva}/habilitar", {"habilitado": "si"})
    assert panel.base.estado.medios[nueva]["habilitado"] is True


def test_una_cuenta_sin_titular_vuelve_al_formulario(panel):
    respuesta = enviar(ingresar(panel, "coord@ucb.edu.bo"), "/panel/medios-pago", {**CUENTA, "titular": ""})
    assert respuesta.status_code == 422 and "a nombre de quién" in respuesta.text and "Banco Unión" in respuesta.text


def test_registrar_un_descuento_para_un_perfil(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo")
    respuesta = enviar(coord, "/panel/descuentos", {"nombre": "Descuento exalumno", "porcentaje": "12,5",
                                                    "perfil": "2", "descripcion": "Acumulable."})
    lista = coord.get(respuesta.headers["location"]).text
    assert "Descuento registrado." in lista and "12,5 %" in lista and "Alumni UCB" in lista
    assert "8 %" in lista  # el de la preparación: 8, no «8.00» ni notación científica


def test_un_porcentaje_redondo_no_se_muestra_en_notacion_cientifica(panel):
    panel.agregar_descuento("Descuento exalumno", "20.00", perfil_id=2)
    lista = ingresar(panel, "coord@ucb.edu.bo").get("/panel/descuentos").text
    assert "20 %" in lista and "E+" not in lista


def test_el_formulario_no_ofrece_perfiles_desactivados(panel):
    pagina = ingresar(panel, "coord@ucb.edu.bo").get("/panel/descuentos/nuevo").text
    assert "Alumni UCB" in pagina and "Profesional externo" not in pagina


def test_el_menu_muestra_pagos_solo_al_coordinador(panel):
    coord = ingresar(panel, "coord@ucb.edu.bo").get("/panel/inicio").text
    ana = ingresar(panel, "ana@ucb.edu.bo").get("/panel/inicio").text
    assert 'href="/panel/medios-pago"' in coord and 'href="/panel/descuentos"' in coord
    assert 'href="/panel/medios-pago"' not in ana and 'href="/panel/descuentos"' not in ana


# --- Matriz de seguridad ---------------------------------------------------------------------------------------

LECTURAS = ["/panel/convocatorias/{v5}/plan", "/panel/medios-pago", "/panel/medios-pago/nuevo",
            "/panel/medios-pago/{cuenta}", "/panel/descuentos", "/panel/descuentos/nuevo",
            "/panel/descuentos/{contado}"]
ESCRITURAS = ["/panel/convocatorias/{borrador}/plan", "/panel/convocatorias/{borrador}/plan/eliminar",
              "/panel/medios-pago", "/panel/medios-pago/{cuenta}", "/panel/medios-pago/{cuenta}/habilitar",
              "/panel/medios-pago/{cuenta}/eliminar", "/panel/descuentos", "/panel/descuentos/{contado}",
              "/panel/descuentos/{contado}/eliminar"]
CONFIGURACION = [r for r in LECTURAS + ESCRITURAS if "/convocatorias/" not in r]
DATOS = {**PLAN, **CUENTA, "porcentaje": "10", "perfil": "", "descripcion": "", "nombre": "Otro"}


def ruta(plantilla: str, panel) -> str:
    return plantilla.format(v5=panel.v5, borrador=panel.borrador, cuenta=panel.cuenta, contado=panel.contado)


def datos_de_negocio(panel) -> str:
    e = panel.base.estado
    return repr((e.planes, e.medios, e.descuentos))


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


@pytest.mark.parametrize("plantilla", LECTURAS)
def test_el_administrador_no_entra(panel, plantilla):
    assert ingresar(panel, "admin@ucb.edu.bo").get(ruta(plantilla, panel)).status_code == 403


@pytest.mark.parametrize("plantilla", ESCRITURAS)
def test_el_administrador_no_modifica_nada(panel, plantilla):
    cliente = ingresar(panel, "admin@ucb.edu.bo")
    antes = datos_de_negocio(panel)
    assert enviar(cliente, ruta(plantilla, panel), DATOS).status_code == 403
    assert datos_de_negocio(panel) == antes


@pytest.mark.parametrize("plantilla", CONFIGURACION)
def test_la_responsable_no_toca_la_configuracion_institucional(panel, plantilla):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    antes = datos_de_negocio(panel)
    url = ruta(plantilla, panel)
    respuesta = ana.get(url) if plantilla in LECTURAS else enviar(ana, url, DATOS)
    assert respuesta.status_code == 403 and datos_de_negocio(panel) == antes


@pytest.mark.parametrize("plantilla", ["/panel/convocatorias/{ajena}/plan", "/panel/convocatorias/{ajena}/plan/eliminar"])
def test_el_plan_fuera_de_su_alcance_responde_404(panel, plantilla):
    ana = ingresar(panel, "ana@ucb.edu.bo")
    url = plantilla.format(ajena=panel.ajena)
    antes = datos_de_negocio(panel)
    if not url.endswith("eliminar"):
        assert ana.get(url).status_code == 404
    assert enviar(ana, url, PLAN).status_code == 404 and datos_de_negocio(panel) == antes


@pytest.mark.parametrize("url", ["/panel/medios-pago/999999", "/panel/descuentos/999999",
                                 "/panel/convocatorias/999999/plan", "/panel/descuentos/abc"])
def test_lo_que_no_existe_responde_404(panel, url):
    assert ingresar(panel, "coord@ucb.edu.bo").get(url).status_code == 404


@pytest.mark.parametrize("plantilla", LECTURAS)
def test_con_permiso_cada_pagina_responde(panel, plantilla):
    assert ingresar(panel, "coord@ucb.edu.bo").get(ruta(plantilla, panel)).status_code == 200
