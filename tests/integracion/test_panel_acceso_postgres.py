"""Acceso al panel contra PostgreSQL real, con los privilegios de la aplicación.

Usa una base propia, migrada desde cero: aquí sí se confirman transacciones. Cada
conexión actúa como chatbot_aplicacion (SET ROLE), así la prueba también comprueba
que los privilegios de la migración 27 alcanzan para todo lo que hace el panel.
Los servicios son los reales: Argon2, reloj del sistema y los repositorios SQL;
solo el correo se guarda en memoria.
"""

from contextlib import contextmanager
from datetime import timedelta

import pytest

from app.adaptadores.salida.postgres.acceso import UnidadDeTrabajoAccesoPostgres
from app.adaptadores.salida.reloj import RelojDelSistema
from app.adaptadores.salida.seguridad.argon2 import HashArgon2
from app.aplicacion.panel.acceso import Enlaces, ServiciosAcceso, huella
from app.aplicacion.panel.intentos import LimiteDeIntentos
from app.aplicacion.panel.usuarios import ServiciosUsuarios
from app.dominio.errores import CredencialesInvalidas, ReglaIncumplida
from app.dominio.seguridad import DatosCuenta
from scripts.migrar import conectar, leer_secuencia, migrar
from tests.dobles_panel import CorreoEnMemoria

CLAVE = "caballo correcto batería grapa"


@pytest.fixture(scope="module")
def sistema(crear_base):
    config, crear = crear_base
    nombre = crear()
    with conectar(config, nombre) as conexion:
        migrar(conexion, leer_secuencia(), salida=lambda _: None)

    @contextmanager
    def conectar_como_aplicacion():
        with conectar(config, nombre) as conexion:
            conexion.execute("SET ROLE chatbot_aplicacion")
            conexion.commit()
            yield conexion

    reloj, correo = RelojDelSistema(), CorreoEnMemoria()
    enlaces = Enlaces(correo, reloj, "http://panel.prueba")
    nueva_unidad = lambda: UnidadDeTrabajoAccesoPostgres(conectar_como_aplicacion)  # noqa: E731
    ventana = timedelta(minutes=15)
    acceso = ServiciosAcceso(nueva_unidad, HashArgon2(), reloj, enlaces,
                             LimiteDeIntentos(reloj, 5, ventana), LimiteDeIntentos(reloj, 20, ventana),
                             LimiteDeIntentos(reloj, 3, ventana))
    usuarios = ServiciosUsuarios(nueva_unidad, enlaces, reloj, frozenset({"ucb.edu.bo"}))

    class Sistema:
        pass

    s = Sistema()
    s.acceso, s.usuarios, s.correo, s.conectar = acceso, usuarios, correo, conectar_como_aplicacion
    s.consulta = lambda sql, parametros=(): _consulta(conectar_como_aplicacion, sql, parametros)

    # El primer administrador, como lo haría scripts/crear_administrador.py.
    s.usuarios.crear_primer_administrador("Administración", "admin.prueba@ucb.edu.bo")
    s.acceso.definir_contrasena(correo.ultimo_token(), CLAVE, CLAVE)
    s.admin = s.acceso.usuario_de_la_sesion(s.acceso.ingresar("admin.prueba@ucb.edu.bo", CLAVE, "10.0.0.1").token)
    return s


def _consulta(conectar_como_aplicacion, sql, parametros):
    with conectar_como_aplicacion() as conexion:
        return conexion.execute(sql, parametros).fetchall()


def activar(sistema, correo: str):
    sistema.acceso.definir_contrasena(sistema.correo.ultimo_token(), CLAVE, CLAVE)
    token = sistema.acceso.ingresar(correo, CLAVE, "10.0.0.2").token
    return token, sistema.acceso.usuario_de_la_sesion(token)


def test_el_administrador_tiene_solo_su_permiso(sistema):
    assert sistema.admin.permisos == {"gestionar_usuarios"}
    assert sistema.admin.programas == frozenset()


def test_la_contrasena_se_guarda_como_argon2id_y_la_sesion_como_huella(sistema):
    [(hash_,)] = sistema.consulta("SELECT hash_contrasena FROM usuarios WHERE id = %s", (sistema.admin.id,))
    assert hash_.startswith("$argon2id$") and CLAVE not in hash_
    sesiones = sistema.consulta("SELECT hash_token FROM sesiones WHERE usuario_id = %s", (sistema.admin.id,))
    assert sesiones and all(len(h) == 64 for (h,) in sesiones)


def test_un_responsable_invitado_ve_los_programas_de_su_carrera(sistema):
    [(carrera,)] = sistema.consulta("SELECT id FROM carreras WHERE responsable_academico_id IS NULL ORDER BY id LIMIT 1")
    sistema.usuarios.invitar(sistema.admin, DatosCuenta("Responsable Prueba", "responsable.prueba@ucb.edu.bo",
                                                        "responsable_academico", carrera_id=carrera))
    _, responsable = activar(sistema, "responsable.prueba@ucb.edu.bo")
    esperados = {p for (p,) in sistema.consulta("SELECT id FROM programas WHERE carrera_id = %s", (carrera,))}
    assert responsable.programas == esperados
    assert "editar_programa" in responsable.permisos and "gestionar_usuarios" not in responsable.permisos
    cuenta = next(c for c in sistema.usuarios.listar(sistema.admin) if c.id == responsable.id)
    assert (cuenta.estado, cuenta.carrera_id) == ("Activa", carrera)


def test_cambiar_a_coordinador_respeta_el_disparador_de_rol_y_avisa_el_reemplazo(sistema):
    [(departamento, coordinador)] = sistema.consulta(
        "SELECT d.id, u.nombre FROM departamentos d JOIN usuarios u ON u.id = d.coordinador_id ORDER BY d.id LIMIT 1")
    resultado = sistema.usuarios.invitar(sistema.admin, DatosCuenta(
        "Cambio Prueba", "cambio.prueba@ucb.edu.bo", "responsable_academico", carrera_id=1))
    cambio = sistema.usuarios.editar(sistema.admin, resultado.usuario_id, DatosCuenta(
        "Cambio Prueba", "cambio.prueba@ucb.edu.bo", "coordinador", departamento_id=departamento))
    assert any(f"Reemplaza a {coordinador}" in aviso for aviso in cambio.avisos)
    assert sistema.consulta("SELECT coordinador_id FROM departamentos WHERE id = %s", (departamento,)) == [
        (resultado.usuario_id,)]
    assert sistema.consulta("SELECT count(*) FROM carreras WHERE responsable_academico_id = %s",
                            (resultado.usuario_id,)) == [(0,)]


def test_el_correo_repetido_se_detecta_sin_distinguir_mayusculas(sistema):
    with pytest.raises(ReglaIncumplida, match="Ya existe"):
        sistema.usuarios.invitar(sistema.admin, DatosCuenta("Otra", "ADMIN.PRUEBA@ucb.edu.bo", "administrador"))


def test_desactivar_revoca_las_sesiones_en_la_base(sistema):
    sistema.usuarios.invitar(sistema.admin, DatosCuenta("Baja Prueba", "baja.prueba@ucb.edu.bo", "administrador"))
    token, persona = activar(sistema, "baja.prueba@ucb.edu.bo")
    sistema.usuarios.desactivar(sistema.admin, persona.id)
    assert sistema.acceso.usuario_de_la_sesion(token) is None
    assert sistema.consulta("SELECT revocada_en IS NOT NULL FROM sesiones WHERE hash_token = %s",
                            (huella(token),)) == [(True,)]
    with pytest.raises(CredencialesInvalidas):
        sistema.acceso.ingresar("baja.prueba@ucb.edu.bo", CLAVE, "10.0.0.2")
    sistema.usuarios.reactivar(sistema.admin, persona.id)
    assert sistema.acceso.ingresar("baja.prueba@ucb.edu.bo", CLAVE, "10.0.0.2")


def test_la_base_impide_usar_un_enlace_dos_veces(sistema):
    sistema.acceso.pedir_restablecimiento("admin.prueba@ucb.edu.bo")
    token = sistema.correo.ultimo_token()
    reloj = RelojDelSistema()
    with sistema.acceso.nueva_unidad() as unidad:
        unidad.enlaces.consumir(huella(token), reloj.ahora())
        unidad.confirmar()
    # Aunque el caso de uso no lo revisara, el disparador de la migración 27 lo rechaza.
    with pytest.raises(ReglaIncumplida), sistema.acceso.nueva_unidad() as unidad:
        unidad.enlaces.consumir(huella(token), reloj.ahora())
        unidad.confirmar()
    with pytest.raises(ReglaIncumplida, match="venció o ya se usó"):
        sistema.acceso.definir_contrasena(token, CLAVE, CLAVE)


def test_el_ultimo_administrador_no_puede_quedar_desactivado(sistema):
    activos = sistema.consulta(
        "SELECT u.id FROM usuarios u JOIN roles r ON r.id = u.rol_id WHERE r.codigo = 'administrador' AND u.activo")
    assert len(activos) >= 1
    with pytest.raises(ReglaIncumplida, match="propia cuenta"):
        sistema.usuarios.desactivar(sistema.admin, sistema.admin.id)
