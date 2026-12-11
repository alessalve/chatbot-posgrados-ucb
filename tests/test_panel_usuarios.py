"""Casos de uso de la gestión de cuentas, con dobles en memoria."""

import pytest

from app.aplicacion.panel.usuarios import AVISO_SIN_CORREO
from app.dominio.errores import NoEncontrado, PermisoDenegado, ReglaIncumplida
from app.dominio.seguridad import DatosCuenta
from tests.dobles_panel import crear_panel

CLAVE = "caballo correcto batería grapa"


@pytest.fixture
def panel():
    p = crear_panel()
    p.admin_id = p.base.agregar_usuario("Admin", "admin@ucb.edu.bo", "administrador", contrasena=CLAVE)
    p.admin = p.acceso.usuario_de_la_sesion(p.acceso.ingresar("admin@ucb.edu.bo", CLAVE, "10.0.0.1").token)
    return p


def responsable(nombre="Ana", correo="ana@ucb.edu.bo", carrera=1) -> DatosCuenta:
    return DatosCuenta(nombre, correo, "responsable_academico", carrera_id=carrera)


# --- Dar acceso -----------------------------------------------------------------------------


def test_invitar_crea_la_cuenta_la_nombra_y_envia_el_enlace(panel):
    resultado = panel.usuarios.invitar(panel.admin, responsable())
    cuenta = panel.usuarios.buscar(panel.admin, resultado.usuario_id)
    assert (cuenta.correo, cuenta.rol, cuenta.carrera_id, cuenta.estado) == (
        "ana@ucb.edu.bo", "responsable_academico", 1, "Invitación pendiente")
    assert resultado.avisos == ["Se envió el enlace de activación a ana@ucb.edu.bo."]
    destinatario, asunto, cuerpo = panel.correo.enviados[-1]
    assert destinatario == "ana@ucb.edu.bo" and "Activa" in asunto and "48 horas" in cuerpo


def test_la_invitada_activa_su_cuenta_y_ve_sus_programas(panel):
    panel.usuarios.invitar(panel.admin, responsable())
    panel.acceso.definir_contrasena(panel.correo.ultimo_token(), CLAVE, CLAVE)
    ana = panel.acceso.usuario_de_la_sesion(panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.2").token)
    assert ana.programas == {10, 11}


def test_no_se_repite_un_correo(panel):
    panel.usuarios.invitar(panel.admin, responsable())
    with pytest.raises(ReglaIncumplida, match="Ya existe"):
        panel.usuarios.invitar(panel.admin, responsable(nombre="Otra", correo="ANA@ucb.edu.bo", carrera=2))


def test_un_correo_de_otro_dominio_no_recibe_acceso(panel):
    with pytest.raises(ReglaIncumplida, match="institucionales"):
        panel.usuarios.invitar(panel.admin, responsable(correo="ana@gmail.com"))
    assert panel.correo.enviados == []


def test_nombrar_a_alguien_en_un_cargo_ocupado_reemplaza_y_avisa(panel):
    panel.usuarios.invitar(panel.admin, responsable())
    resultado = panel.usuarios.invitar(panel.admin, responsable("Beto", "beto@ucb.edu.bo"))
    assert "Reemplaza a Ana como responsable de Ingeniería de Sistemas." in resultado.avisos
    assert panel.base.estado.carreras[1]["responsable"] == resultado.usuario_id


def test_si_el_correo_falla_la_cuenta_queda_y_se_avisa(panel):
    panel.correo.falla = True
    resultado = panel.usuarios.invitar(panel.admin, responsable())
    assert resultado.avisos == [AVISO_SIN_CORREO]
    panel.correo.falla = False
    panel.usuarios.reenviar_invitacion(panel.admin, resultado.usuario_id)
    assert panel.correo.enviados[-1][0] == "ana@ucb.edu.bo"


def test_un_error_a_mitad_de_camino_no_deja_nada_guardado(panel):
    antes = dict(panel.base.estado.usuarios)
    with pytest.raises(ReglaIncumplida, match="no existe"):
        panel.usuarios.invitar(panel.admin, responsable(carrera=99))
    assert panel.base.estado.usuarios == antes  # la unidad de trabajo revirtió la cuenta creada


# --- Editar -----------------------------------------------------------------------------------


def test_cambiar_de_rol_quita_los_cargos_y_asignaciones_anteriores(panel):
    ana = panel.usuarios.invitar(panel.admin, responsable()).usuario_id
    panel.base.estado.asignaciones.add((ana, 20))
    panel.usuarios.editar(panel.admin, ana, DatosCuenta("Ana", "ana@ucb.edu.bo", "coordinador", departamento_id=1))
    assert panel.base.estado.carreras[1]["responsable"] is None
    assert panel.base.estado.departamentos[1]["coordinador"] == ana
    assert panel.base.estado.asignaciones == set()


def test_cambiar_el_correo_anula_la_invitacion_pendiente(panel):
    ana = panel.usuarios.invitar(panel.admin, responsable()).usuario_id
    viejo = panel.correo.ultimo_token()
    panel.usuarios.editar(panel.admin, ana, responsable(correo="ana.perez@ucb.edu.bo"))
    assert panel.acceso.revisar_enlace(viejo) is None


def test_no_se_puede_quitar_el_correo_a_quien_ya_ingreso(panel):
    with pytest.raises(ReglaIncumplida, match="necesita su correo"):
        panel.usuarios.editar(panel.admin, panel.admin_id, DatosCuenta("Admin", "", "administrador"))


def test_el_administrador_no_cambia_su_propio_rol(panel):
    with pytest.raises(ReglaIncumplida, match="propio rol"):
        panel.usuarios.editar(panel.admin, panel.admin_id,
                              DatosCuenta("Admin", "admin@ucb.edu.bo", "coordinador", departamento_id=1))


def test_editar_una_cuenta_inexistente_da_404(panel):
    with pytest.raises(NoEncontrado):
        panel.usuarios.editar(panel.admin, 999, responsable())


# --- Desactivar y reactivar ------------------------------------------------------------------------


def test_desactivar_cierra_sus_sesiones_y_reactivar_le_devuelve_el_acceso(panel):
    ana = panel.usuarios.invitar(panel.admin, responsable()).usuario_id
    panel.acceso.definir_contrasena(panel.correo.ultimo_token(), CLAVE, CLAVE)
    token = panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.2").token
    panel.usuarios.desactivar(panel.admin, ana)
    assert panel.acceso.usuario_de_la_sesion(token) is None
    assert panel.usuarios.buscar(panel.admin, ana).estado == "Desactivada"
    panel.usuarios.reactivar(panel.admin, ana)
    assert panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.2")


def test_desactivar_anula_la_invitacion_pendiente(panel):
    ana = panel.usuarios.invitar(panel.admin, responsable()).usuario_id
    panel.usuarios.desactivar(panel.admin, ana)
    assert panel.acceso.revisar_enlace(panel.correo.ultimo_token()) is None
    with pytest.raises(ReglaIncumplida, match="desactivada"):
        panel.usuarios.reenviar_invitacion(panel.admin, ana)


def test_el_administrador_no_se_desactiva_a_si_mismo(panel):
    with pytest.raises(ReglaIncumplida, match="propia cuenta"):
        panel.usuarios.desactivar(panel.admin, panel.admin_id)


def test_se_puede_desactivar_a_otro_administrador_si_queda_uno(panel):
    luis = panel.usuarios.invitar(panel.admin, DatosCuenta("Luis", "luis@ucb.edu.bo", "administrador")).usuario_id
    panel.usuarios.desactivar(panel.admin, luis)
    assert panel.base.estado.usuarios[luis]["activo"] is False


def test_nunca_queda_el_sistema_sin_administrador_activo(panel):
    # Dos administradores se desactivan uno al otro casi al mismo tiempo: cuando llega
    # el segundo pedido, quien lo hace ya no está activo y no se permite.
    luis = panel.usuarios.invitar(panel.admin, DatosCuenta("Luis", "luis@ucb.edu.bo", "administrador")).usuario_id
    panel.base.estado.usuarios[panel.admin_id]["activo"] = False
    with pytest.raises(ReglaIncumplida, match="único administrador"):
        panel.usuarios.desactivar(panel.admin, luis)
    with pytest.raises(ReglaIncumplida, match="único administrador"):
        panel.usuarios.editar(panel.admin, luis, DatosCuenta("Luis", "luis@ucb.edu.bo", "coordinador",
                                                             departamento_id=1))


def test_reenviar_a_quien_ya_activo_su_cuenta_se_rechaza(panel):
    with pytest.raises(ReglaIncumplida, match="ya activó"):
        panel.usuarios.reenviar_invitacion(panel.admin, panel.admin_id)


# --- Permisos ---------------------------------------------------------------------------------------


def test_sin_el_permiso_gestionar_usuarios_no_se_puede_nada(panel):
    ana = panel.usuarios.invitar(panel.admin, responsable()).usuario_id
    panel.acceso.definir_contrasena(panel.correo.ultimo_token(), CLAVE, CLAVE)
    actor = panel.acceso.usuario_de_la_sesion(panel.acceso.ingresar("ana@ucb.edu.bo", CLAVE, "10.0.0.2").token)
    operaciones = [
        lambda: panel.usuarios.listar(actor),
        lambda: panel.usuarios.buscar(actor, ana),
        lambda: panel.usuarios.opciones(actor),
        lambda: panel.usuarios.invitar(actor, responsable("X", "x@ucb.edu.bo", 2)),
        lambda: panel.usuarios.editar(actor, ana, responsable()),
        lambda: panel.usuarios.reenviar_invitacion(actor, ana),
        lambda: panel.usuarios.desactivar(actor, panel.admin_id),
        lambda: panel.usuarios.reactivar(actor, ana),
    ]
    for operacion in operaciones:
        with pytest.raises(PermisoDenegado):
            operacion()


# --- Primer administrador ------------------------------------------------------------------------------


def test_el_primer_administrador_solo_se_crea_si_no_hay_otro():
    panel = crear_panel()
    resultado = panel.usuarios.crear_primer_administrador("Admin", "admin@ucb.edu.bo")
    assert panel.base.estado.usuarios[resultado.usuario_id]["rol"] == "administrador"
    assert "Activa" in panel.correo.enviados[-1][1]
    with pytest.raises(ReglaIncumplida, match="Ya existe un administrador"):
        panel.usuarios.crear_primer_administrador("Otro", "otro@ucb.edu.bo")
