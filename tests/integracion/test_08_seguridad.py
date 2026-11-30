"""Restricciones y permisos de la migración 08.

Los permisos se prueban con SET ROLE chatbot_aplicacion: la conexión actúa con los
privilegios exactos que tendrá la aplicación.
"""

import pytest

from tests.integracion.conftest import rechaza

HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"  # forma de un hash Argon2id, ficticio


def departamento(bd, nombre=None):
    if nombre:
        return bd.execute("INSERT INTO departamentos (nombre) VALUES (%s) RETURNING id", (nombre,)).fetchone()[0]
    return bd.execute("SELECT id FROM departamentos LIMIT 1").fetchone()[0]


def usuario(bd, correo="persona@ejemplo.test", depto=None):
    return bd.execute(
        "INSERT INTO usuarios (nombre, correo, hash_contrasena, departamento_id) VALUES ('Persona', %s, %s, %s) RETURNING id",
        (correo, HASH, depto or departamento(bd)),
    ).fetchone()[0]


# --- Usuarios y sesiones ---------------------------------------------------------------


def test_correo_unico_sin_distinguir_mayusculas(bd):
    usuario(bd, "Coordinacion@Ejemplo.test")
    assert rechaza(bd, "INSERT INTO usuarios (nombre, correo, hash_contrasena, departamento_id) "
                       "VALUES ('Otra', 'coordinacion@ejemplo.test', %s, %s)", (HASH, departamento(bd)))


@pytest.mark.parametrize("hash_", ["123456", "$2b$12$bcrypt", ""])
def test_solo_se_aceptan_hashes_argon2id(bd, hash_):
    assert rechaza(bd, "INSERT INTO usuarios (nombre, correo, hash_contrasena, departamento_id) "
                       "VALUES ('X', 'x@ejemplo.test', %s, %s)", (hash_, departamento(bd)))


def test_la_sesion_guarda_el_hash_del_token_y_expira_despues(bd):
    persona = usuario(bd)
    assert rechaza(bd, "INSERT INTO sesiones (usuario_id, hash_token, expira_en) VALUES (%s, 'token-en-claro', now() + interval '1 hour')", (persona,))
    assert rechaza(bd, "INSERT INTO sesiones (usuario_id, hash_token, expira_en) VALUES (%s, %s, now() - interval '1 hour')", (persona, "a" * 64))


# --- Asignaciones y alcance ---------------------------------------------------------------


def test_responsable_academico_por_carrera(bd):
    persona = usuario(bd)
    carrera, depto = bd.execute("SELECT id, departamento_id FROM carreras LIMIT 1").fetchone()
    assert not rechaza(bd, "INSERT INTO asignaciones (usuario_id, departamento_id, rol, carrera_id) "
                           "VALUES (%s, %s, 'responsable_academico', %s)", (persona, depto, carrera))
    permisos = {f[0] for f in bd.execute("SELECT operacion FROM permisos_roles WHERE rol = 'responsable_academico'")}
    # Migración 10: también publica.
    assert {"registrar_programa", "editar_programa", "duplicar_programa", "publicar_convocatoria"} <= permisos
    assert "confirmar_inscripciones" not in permisos


def test_no_se_asigna_una_carrera_de_otro_departamento(bd):
    otro = departamento(bd, "Departamento de prueba")
    persona = usuario(bd, depto=otro)
    carrera = bd.execute("SELECT id FROM carreras LIMIT 1").fetchone()[0]  # es de Ingeniería
    assert rechaza(bd, "INSERT INTO asignaciones (usuario_id, departamento_id, rol, carrera_id) "
                       "VALUES (%s, %s, 'responsable_academico', %s)", (persona, otro, carrera))


def test_una_asignacion_no_se_repite_y_tiene_un_solo_alcance(bd):
    persona = usuario(bd)
    depto = departamento(bd)
    insertar = "INSERT INTO asignaciones (usuario_id, departamento_id, rol) VALUES (%s, %s, 'coordinador')"
    bd.execute(insertar, (persona, depto))
    assert rechaza(bd, insertar, (persona, depto))
    carrera = bd.execute("SELECT id FROM carreras LIMIT 1").fetchone()[0]
    programa = bd.execute("SELECT id FROM programas LIMIT 1").fetchone()[0]
    assert rechaza(bd, "INSERT INTO asignaciones (usuario_id, departamento_id, rol, carrera_id, programa_id) "
                       "VALUES (%s, %s, 'coordinador', %s, %s)", (persona, depto, carrera, programa))


# --- Auditoría ---------------------------------------------------------------------------


def test_modificar_exige_motivo(bd):
    persona = usuario(bd)
    insertar = ("INSERT INTO auditoria (tabla, registro_id, accion, datos_antes, datos_despues, motivo, usuario_id) "
                "VALUES ('convocatorias', 1, 'modificar', '{\"fecha_inicio_programada\": \"2026-11-24\"}', "
                "'{\"fecha_inicio_programada\": \"2026-12-01\"}', %s, %s)")
    assert rechaza(bd, insertar, (None, persona))
    assert rechaza(bd, insertar, ("  ", persona))
    assert not rechaza(bd, insertar, ("Postergación para alcanzar el mínimo de inscritos", persona))


def test_eliminar_datos_personales_no_guarda_los_datos(bd):
    persona = usuario(bd)
    assert rechaza(bd, "INSERT INTO auditoria (tabla, registro_id, accion, datos_antes, usuario_id) "
                       "VALUES ('interesados', 1, 'eliminar_datos_personales', '{\"telefono\": \"+59100000001\"}', %s)", (persona,))


def test_auditoria_de_tablas_con_clave_de_texto(bd):
    persona = usuario(bd)
    assert not rechaza(bd, "INSERT INTO auditoria (tabla, registro_clave, accion, usuario_id) "
                           "VALUES ('perfiles_postulante', 'alumni', 'crear', %s)", (persona,))
    assert rechaza(bd, "INSERT INTO auditoria (tabla, registro_id, registro_clave, accion, usuario_id) "
                       "VALUES ('perfiles_postulante', 1, 'alumni', 'crear', %s)", (persona,))


# --- Permisos del rol de la aplicación ----------------------------------------------------


@pytest.fixture
def como_aplicacion(bd):
    persona = usuario(bd)
    bd.execute("INSERT INTO auditoria (tabla, registro_id, accion, usuario_id) VALUES ('convocatorias', 1, 'crear', %s)", (persona,))
    bd.execute("SET LOCAL ROLE chatbot_aplicacion")
    return bd


def test_la_aplicacion_atiende_el_chat(como_aplicacion):
    bd = como_aplicacion
    assert not rechaza(bd, "INSERT INTO conversaciones (canal, identificador_externo) VALUES ('web', 'sesion-permisos')")
    assert not rechaza(bd, "UPDATE convocatorias SET horario_general = horario_general")
    assert not rechaza(bd, "INSERT INTO auditoria (tabla, registro_id, accion, usuario_id) "
                           "SELECT 'convocatorias', 1, 'crear', id FROM usuarios LIMIT 1")


@pytest.mark.parametrize("operacion", [
    "UPDATE auditoria SET motivo = 'borrar huellas'",
    "DELETE FROM auditoria",
    "DELETE FROM convocatorias",
    "DELETE FROM mensajes",
    "TRUNCATE conversaciones",
    "CREATE TABLE intrusa (x int)",
    "DROP TABLE programas",
    "UPDATE perfiles_postulante SET nombre = 'otro'",
    "INSERT INTO migraciones_aplicadas (archivo, sha256, ejecutada) VALUES ('x', repeat('a', 64), true)",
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
