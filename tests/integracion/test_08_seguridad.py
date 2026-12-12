"""Restricciones y permisos de la migración 08.

Los permisos se prueban con SET ROLE chatbot_aplicacion: la conexión actúa con los
privilegios exactos que tendrá la aplicación.
"""

import pytest

from tests.integracion.conftest import rechaza

HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"  # forma de un hash Argon2id, ficticio


def usuario(bd, correo="persona@ejemplo.test", rol="coordinador"):
    # Migración 23: el rol es del usuario y ya no tiene departamento.
    return bd.execute(
        "INSERT INTO usuarios (nombre, correo, hash_contrasena, rol_id) "
        "VALUES ('Persona', %s, %s, (SELECT id FROM roles WHERE codigo = %s)) RETURNING id",
        (correo, HASH, rol),
    ).fetchone()[0]


# --- Usuarios y sesiones ---------------------------------------------------------------


def test_correo_unico_sin_distinguir_mayusculas(bd):
    usuario(bd, "Coordinacion@Ejemplo.test")
    assert rechaza(bd, "INSERT INTO usuarios (nombre, correo, hash_contrasena, rol_id) "
                       "VALUES ('Otra', 'coordinacion@ejemplo.test', %s, (SELECT id FROM roles WHERE codigo = 'coordinador'))", (HASH,))


@pytest.mark.parametrize("hash_", ["123456", "$2b$12$bcrypt", ""])
def test_solo_se_aceptan_hashes_argon2id(bd, hash_):
    assert rechaza(bd, "INSERT INTO usuarios (nombre, correo, hash_contrasena, rol_id) "
                       "VALUES ('X', 'x@ejemplo.test', %s, (SELECT id FROM roles WHERE codigo = 'coordinador'))", (hash_,))


def test_la_sesion_guarda_el_hash_del_token_y_expira_despues(bd):
    persona = usuario(bd)
    assert rechaza(bd, "INSERT INTO sesiones (usuario_id, hash_token, expira_en) VALUES (%s, 'token-en-claro', now() + interval '1 hour')", (persona,))
    assert rechaza(bd, "INSERT INTO sesiones (usuario_id, hash_token, expira_en) VALUES (%s, %s, now() - interval '1 hour')", (persona, "a" * 64))


# --- Permisos del responsable académico ------------------------------------------------------
# El alcance (qué programas ve cada usuario) se prueba en test_23_usuarios_y_alcance.py.


def test_permisos_del_responsable_academico(bd):
    permisos = {f[0] for f in bd.execute(
        "SELECT p.codigo FROM roles_permisos rp JOIN roles r ON r.id = rp.rol_id "
        "JOIN permisos p ON p.id = rp.permiso_id WHERE r.codigo = 'responsable_academico'"
    )}
    # Migración 10: también publica. Migración 22: también ve interesados y confirma
    # inscripciones dentro de su alcance; las cuentas solo las gestiona el administrador.
    # Migración 30 (decisión del 12/12/2026): sobre las personas de su alcance hace lo
    # mismo que el coordinador (editar, planillas e invitaciones). La configuración
    # institucional y las asignaciones siguen siendo solo del coordinador.
    assert {"registrar_programa", "editar_programa", "duplicar_programa", "publicar_convocatoria",
            "ver_interesados", "confirmar_inscripciones", "editar_interesados", "importar_planillas",
            "enviar_invitaciones"} == permisos


# --- Sin auditoría (migración 12) ----------------------------------------------------------


def test_la_auditoria_de_cambios_ya_no_existe(bd):
    # Decisión del 30/11/2026: la edición desde el panel no registra quién ni por qué.
    assert bd.execute("SELECT to_regclass('auditoria')").fetchone()[0] is None


# --- Permisos del rol de la aplicación ----------------------------------------------------


@pytest.fixture
def como_aplicacion(bd):
    bd.execute("SET LOCAL ROLE chatbot_aplicacion")
    return bd


def test_la_aplicacion_atiende_el_chat_y_edita(como_aplicacion):
    bd = como_aplicacion
    assert not rechaza(bd, "INSERT INTO conversaciones (canal, identificador_externo) VALUES ('web', 'sesion-permisos')")
    # Migración 25: la revisión la incrementa la base al editar.
    assert not rechaza(bd, "UPDATE convocatorias SET horario_general = horario_general")


@pytest.mark.parametrize("operacion", [
    "DELETE FROM mensajes",
    "TRUNCATE conversaciones",
    "CREATE TABLE intrusa (x int)",
    "DROP TABLE programas",
    "DELETE FROM perfiles_postulante",
    "INSERT INTO mantenimiento.migraciones_aplicadas (archivo, sha256, ejecutada) VALUES ('x', repeat('a', 64), true)",
])
def test_la_aplicacion_no_puede(como_aplicacion, operacion):
    bd = como_aplicacion
    try:
        with bd.transaction():
            bd.execute(operacion)
    except Exception as error:  # noqa: BLE001 — permiso denegado o, para DROP, dueño requerido
        assert "permission denied" in str(error) or "must be owner" in str(error), error
    else:
        pytest.fail(f"La aplicación pudo ejecutar: {operacion}")
