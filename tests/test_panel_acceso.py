"""Casos de uso del acceso al panel, con dobles en memoria (sin base de datos)."""

from datetime import timedelta

import pytest

from app.aplicacion.panel.acceso import huella
from app.dominio.errores import CredencialesInvalidas, DemasiadosIntentos, ReglaIncumplida
from tests.dobles_panel import crear_panel

CLAVE = "caballo correcto batería grapa"


@pytest.fixture
def panel():
    p = crear_panel()
    p.ana = p.base.agregar_usuario("Ana", "ana@ucb.edu.bo", "responsable_academico", contrasena=CLAVE)
    p.base.estado.carreras[1]["responsable"] = p.ana
    return p


# --- Ingreso ---------------------------------------------------------------------------------


def test_ingresar_crea_una_sesion_que_identifica_al_usuario(panel):
    sesion = panel.acceso.ingresar("  ANA@ucb.edu.bo ", CLAVE, "10.0.0.1")
    usuario = panel.acceso.usuario_de_la_sesion(sesion.token)
    assert (usuario.id, usuario.rol, usuario.programas) == (panel.ana, "responsable_academico", {10, 11})
    assert "editar_programa" in usuario.permisos and "gestionar_usuarios" not in usuario.permisos


def test_la_base_guarda_solo_la_huella_del_token(panel):
    sesion = panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.1")
    assert list(panel.base.estado.sesiones) == [huella(sesion.token)]
    assert sesion.token not in panel.base.estado.sesiones


def test_ingresar_registra_el_ultimo_acceso(panel):
    panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.1")
    assert panel.base.estado.usuarios[panel.ana]["ultimo_acceso"] == panel.reloj.ahora()


@pytest.mark.parametrize(("correo", "contrasena"), [
    ("ana@ucb.edu.bo", "otra contraseña larga"),
    ("nadie@ucb.edu.bo", CLAVE),
])
def test_el_mismo_mensaje_si_el_correo_no_existe_o_la_contrasena_falla(panel, correo, contrasena):
    with pytest.raises(CredencialesInvalidas) as error:
        panel.acceso.ingresar(correo, contrasena, "10.0.0.1")
    assert error.value.mensaje == "El correo o la contraseña no son correctos."


def test_si_el_correo_no_existe_igual_se_verifica_un_hash(panel):
    # Así la respuesta tarda lo mismo y no revela, por el tiempo, quién tiene cuenta.
    antes = panel.hashes.verificaciones
    with pytest.raises(CredencialesInvalidas):
        panel.acceso.ingresar("nadie@ucb.edu.bo", CLAVE, "10.0.0.1")
    assert panel.hashes.verificaciones == antes + 1


def test_una_cuenta_desactivada_o_sin_activar_no_ingresa(panel):
    panel.base.agregar_usuario("Luis", "luis@ucb.edu.bo", "coordinador")  # sin contraseña
    panel.base.estado.usuarios[panel.ana]["activo"] = False
    for correo in ("ana@ucb.edu.bo", "luis@ucb.edu.bo"):
        with pytest.raises(CredencialesInvalidas):
            panel.acceso.ingresar(correo, CLAVE, "10.0.0.1")


# --- Límite de intentos -------------------------------------------------------------------------


def fallar(panel, veces, correo="ana@ucb.edu.bo", ip="10.0.0.1"):
    for _ in range(veces):
        with pytest.raises(CredencialesInvalidas):
            panel.acceso.ingresar(correo, "contraseña equivocada", ip)


def test_cinco_fallos_bloquean_el_correo_quince_minutos_aunque_la_sexta_sea_correcta(panel):
    fallar(panel, 5)
    with pytest.raises(DemasiadosIntentos, match="15 minutos"):
        panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.2")
    panel.reloj.avanzar(minutes=14)
    with pytest.raises(DemasiadosIntentos, match="1 minutos"):
        panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.2")
    panel.reloj.avanzar(minutes=1)
    assert panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.2")


def test_un_ingreso_correcto_reinicia_el_contador_del_correo(panel):
    fallar(panel, 4)
    panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.1")
    fallar(panel, 4)
    assert panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.1")


def test_una_ip_que_prueba_muchos_correos_se_bloquea(panel):
    for numero in range(20):
        fallar(panel, 1, correo=f"persona{numero}@ucb.edu.bo", ip="10.9.9.9")
    with pytest.raises(DemasiadosIntentos):
        panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.9.9.9")
    assert panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.1")  # otra IP sí puede


# --- Sesión -------------------------------------------------------------------------------------


@pytest.mark.parametrize("token", [None, "", "token-inventado"])
def test_sin_token_valido_no_hay_usuario(panel, token):
    assert panel.acceso.usuario_de_la_sesion(token) is None


def test_la_sesion_vence_por_inactividad_y_por_duracion(panel):
    inicio = panel.reloj.ahora()
    token = panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.1").token
    # Usarla cada 29 minutos la mantiene viva… hasta las 8 horas (16 × 29 min = 7 h 44 min).
    for _ in range(16):
        panel.reloj.avanzar(minutes=29)
        assert panel.acceso.usuario_de_la_sesion(token) is not None
    panel.reloj.avanzar(minutes=16)  # 8 h exactas desde el ingreso
    assert panel.reloj.ahora() - inicio == timedelta(hours=8)
    assert panel.acceso.usuario_de_la_sesion(token) is None

    otra = panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.1").token
    panel.reloj.avanzar(minutes=30)  # …y dejarla 30 minutos la cierra
    assert panel.acceso.usuario_de_la_sesion(otra) is None


def test_el_ultimo_uso_se_guarda_a_lo_sumo_una_vez_por_minuto(panel):
    token = panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.1").token
    panel.acceso.usuario_de_la_sesion(token)
    primero = panel.base.estado.sesiones[huella(token)]["uso"]
    panel.reloj.avanzar(seconds=30)
    panel.acceso.usuario_de_la_sesion(token)
    assert panel.base.estado.sesiones[huella(token)]["uso"] == primero
    panel.reloj.avanzar(seconds=31)
    panel.acceso.usuario_de_la_sesion(token)
    assert panel.base.estado.sesiones[huella(token)]["uso"] == panel.reloj.ahora()


def test_salir_revoca_la_sesion(panel):
    token = panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.1").token
    panel.acceso.salir(token)
    assert panel.acceso.usuario_de_la_sesion(token) is None


def test_desactivar_la_cuenta_corta_la_sesion_en_la_siguiente_solicitud(panel):
    token = panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.1").token
    panel.base.estado.usuarios[panel.ana]["activo"] = False
    assert panel.acceso.usuario_de_la_sesion(token) is None


# --- Enlaces de activación y restablecimiento ------------------------------------------------------


@pytest.fixture
def invitado(panel):
    """Luis recibió el enlace de activación (como lo haría el administrador)."""
    luis = panel.base.agregar_usuario("Luis", "luis@ucb.edu.bo", "administrador")
    with panel.acceso.nueva_unidad() as unidad:
        token = panel.acceso.enlaces.emitir(unidad, luis, "activar_cuenta")
        unidad.confirmar()
    return luis, token


def test_activar_la_cuenta_define_la_contrasena_y_permite_ingresar(panel, invitado):
    luis, token = invitado
    estado = panel.acceso.revisar_enlace(token)
    assert (estado.nombre, estado.correo, estado.finalidad) == ("Luis", "luis@ucb.edu.bo", "activar_cuenta")
    assert panel.acceso.definir_contrasena(token, CLAVE, CLAVE) == "luis@ucb.edu.bo"
    assert panel.acceso.ingresar("luis@ucb.edu.bo", CLAVE, "10.0.0.1")


def test_el_enlace_sirve_una_sola_vez(panel, invitado):
    _, token = invitado
    panel.acceso.definir_contrasena(token, CLAVE, CLAVE)
    assert panel.acceso.revisar_enlace(token) is None
    with pytest.raises(ReglaIncumplida, match="venció o ya se usó"):
        panel.acceso.definir_contrasena(token, "otra frase bastante larga", "otra frase bastante larga")


def test_el_enlace_de_activacion_vence_a_las_48_horas(panel, invitado):
    _, token = invitado
    panel.reloj.avanzar(hours=48)
    assert panel.acceso.revisar_enlace(token) is None
    with pytest.raises(ReglaIncumplida, match="venció"):
        panel.acceso.definir_contrasena(token, CLAVE, CLAVE)


def test_una_contrasena_debil_no_consume_el_enlace(panel, invitado):
    _, token = invitado
    with pytest.raises(ReglaIncumplida, match="12"):
        panel.acceso.definir_contrasena(token, "corta", "corta")
    assert panel.acceso.revisar_enlace(token) is not None


def test_emitir_un_enlace_nuevo_anula_el_anterior(panel, invitado):
    luis, viejo = invitado
    with panel.acceso.nueva_unidad() as unidad:
        nuevo = panel.acceso.enlaces.emitir(unidad, luis, "activar_cuenta")
        unidad.confirmar()
    assert panel.acceso.revisar_enlace(viejo) is None
    assert panel.acceso.revisar_enlace(nuevo) is not None


def test_restablecer_envia_un_enlace_de_una_hora_y_cierra_las_sesiones(panel):
    abierta = panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.1").token
    panel.acceso.pedir_restablecimiento("Ana@ucb.edu.bo")
    destinatario, asunto, cuerpo = panel.correo.enviados[-1]
    assert destinatario == "ana@ucb.edu.bo" and "Restablece" in asunto and "1 hora" in cuerpo
    token = panel.correo.ultimo_token()
    nueva = "una frase nueva y bastante larga"
    panel.acceso.definir_contrasena(token, nueva, nueva)
    assert panel.acceso.usuario_de_la_sesion(abierta) is None
    assert panel.acceso.ingresar("ana@ucb.edu.bo", nueva, "10.0.0.1")
    with pytest.raises(CredencialesInvalidas):
        panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.1")


def test_el_enlace_de_restablecimiento_vence_en_una_hora(panel):
    panel.acceso.pedir_restablecimiento("ana@ucb.edu.bo")
    panel.reloj.avanzar(hours=1)
    assert panel.acceso.revisar_enlace(panel.correo.ultimo_token()) is None


def test_restablecer_un_correo_sin_cuenta_no_envia_nada_ni_lo_revela(panel):
    assert panel.acceso.pedir_restablecimiento("nadie@ucb.edu.bo") is None
    assert panel.correo.enviados == []


def test_restablecer_una_cuenta_sin_activar_reenvia_la_activacion(panel):
    panel.base.agregar_usuario("Luis", "luis@ucb.edu.bo", "administrador")
    panel.acceso.pedir_restablecimiento("luis@ucb.edu.bo")
    assert "Activa tu acceso" in panel.correo.enviados[-1][1]


def test_como_mucho_tres_pedidos_de_restablecimiento_cada_15_minutos(panel):
    for _ in range(5):
        panel.acceso.pedir_restablecimiento("ana@ucb.edu.bo")
    assert len(panel.correo.enviados) == 3
    panel.reloj.avanzar(minutes=15)
    panel.acceso.pedir_restablecimiento("ana@ucb.edu.bo")
    assert len(panel.correo.enviados) == 4


def test_si_el_correo_falla_el_pedido_no_da_error(panel):
    panel.correo.falla = True
    panel.acceso.pedir_restablecimiento("ana@ucb.edu.bo")  # se registra; la respuesta no cambia
