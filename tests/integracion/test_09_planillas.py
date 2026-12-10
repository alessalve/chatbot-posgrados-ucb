"""Restricciones de la migración 09: inscripciones, invitaciones y planillas."""

import pytest

from tests.integracion.conftest import rechaza

HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"


@pytest.fixture
def escenario(bd):
    """Coordinador, una persona inscrita en la V5, el grupo de la V5 y el de otra versión.

    Desde la migración 13 solo hay grupos de estudiantes: el de docentes se retiró."""
    depto, convocatoria = bd.execute(
        "SELECT p.departamento_id, c.id FROM convocatorias c JOIN programas p ON p.id = c.programa_id LIMIT 1"
    ).fetchone()
    coordinador = bd.execute(
        "INSERT INTO usuarios (nombre, correo, hash_contrasena, departamento_id) "
        "VALUES ('Coordinación', 'coordinacion@ejemplo.test', %s, %s) RETURNING id", (HASH, depto),
    ).fetchone()[0]
    persona = bd.execute(
        "INSERT INTO interesados (nombres, telefono, canal_origen) VALUES ('Persona', '+59100000002', 'web') RETURNING id"
    ).fetchone()[0]
    inscripcion = bd.execute(
        "INSERT INTO inscripciones (interesado_id, convocatoria_id, perfil, confirmado_por) "
        "VALUES (%s, %s, 'alumni', %s) RETURNING id", (persona, convocatoria, coordinador),
    ).fetchone()[0]
    otra = bd.execute("SELECT id FROM convocatorias WHERE id <> %s LIMIT 1", (convocatoria,)).fetchone()[0]
    grupos = {
        nombre: bd.execute(
            "INSERT INTO enlaces (convocatoria_id, tipo, url) VALUES (%s, 'grupo_estudiantes', %s) RETURNING id",
            (id_convocatoria, f"https://chat.whatsapp.com/{nombre}"),
        ).fetchone()[0]
        for nombre, id_convocatoria in (("grupo_estudiantes", convocatoria), ("otra_version", otra))
    }
    return {"coordinador": coordinador, "persona": persona, "inscripcion": inscripcion, "grupos": grupos,
            "convocatoria": convocatoria}


INVITAR_INSCRITO = ("INSERT INTO envios_invitacion (enlace_id, inscripcion_id, solicitado_por) VALUES (%s, %s, %s)")


# --- Inscripciones ---------------------------------------------------------------------------


def test_una_inscripcion_vigente_por_persona_y_convocatoria(bd, escenario):
    e = escenario
    insertar = ("INSERT INTO inscripciones (interesado_id, convocatoria_id, perfil, confirmado_por) "
                "VALUES (%s, %s, 'alumni', %s)")
    assert rechaza(bd, insertar, (e["persona"], e["convocatoria"], e["coordinador"]))
    bd.execute("UPDATE inscripciones SET retirada_en = now() WHERE id = %s", (e["inscripcion"],))
    assert not rechaza(bd, insertar, (e["persona"], e["convocatoria"], e["coordinador"]))


def test_la_inscripcion_exige_perfil_y_quien_la_confirmo(bd, escenario):
    e = escenario
    assert rechaza(bd, "INSERT INTO inscripciones (interesado_id, convocatoria_id, confirmado_por) VALUES (%s, %s, %s)",
                   (e["persona"], e["convocatoria"], e["coordinador"]))
    assert rechaza(bd, "INSERT INTO inscripciones (interesado_id, convocatoria_id, perfil) VALUES (%s, %s, 'alumni')",
                   (e["persona"], e["convocatoria"]))


# --- Invitaciones ---------------------------------------------------------------------------


def test_invitar_a_un_inscrito_a_su_grupo(bd, escenario):
    e = escenario
    assert not rechaza(bd, INVITAR_INSCRITO, (e["grupos"]["grupo_estudiantes"], e["inscripcion"], e["coordinador"]))


def test_un_inscrito_no_va_al_grupo_de_otra_version(bd, escenario):
    e = escenario
    assert rechaza(bd, INVITAR_INSCRITO, (e["grupos"]["otra_version"], e["inscripcion"], e["coordinador"]))


def test_un_inscrito_retirado_no_recibe_el_enlace(bd, escenario):
    e = escenario
    bd.execute("UPDATE inscripciones SET retirada_en = now() WHERE id = %s", (e["inscripcion"],))
    assert rechaza(bd, INVITAR_INSCRITO, (e["grupos"]["grupo_estudiantes"], e["inscripcion"], e["coordinador"]))


def test_la_invitacion_exige_una_inscripcion(bd, escenario):
    e = escenario
    assert rechaza(bd, "INSERT INTO envios_invitacion (enlace_id, solicitado_por) VALUES (%s, %s)",
                   (e["grupos"]["grupo_estudiantes"], e["coordinador"]))


def test_nadie_recibe_dos_veces_la_misma_invitacion_pero_un_fallo_se_reintenta(bd, escenario):
    e = escenario
    grupo = e["grupos"]["grupo_estudiantes"]
    envio = bd.execute(INVITAR_INSCRITO + " RETURNING id", (grupo, e["inscripcion"], e["coordinador"])).fetchone()[0]
    assert rechaza(bd, INVITAR_INSCRITO, (grupo, e["inscripcion"], e["coordinador"]))
    bd.execute("UPDATE envios_invitacion SET estado = 'fallido', detalle_error = 'Número sin WhatsApp' WHERE id = %s", (envio,))
    assert not rechaza(bd, INVITAR_INSCRITO, (grupo, e["inscripcion"], e["coordinador"]))


def test_estado_enviado_exige_fecha_e_id_de_meta(bd, escenario):
    e = escenario
    envio = bd.execute(INVITAR_INSCRITO + " RETURNING id",
                       (e["grupos"]["grupo_estudiantes"], e["inscripcion"], e["coordinador"])).fetchone()[0]
    assert rechaza(bd, "UPDATE envios_invitacion SET estado = 'enviado' WHERE id = %s", (envio,))
    assert rechaza(bd, "UPDATE envios_invitacion SET estado = 'fallido' WHERE id = %s", (envio,))
    assert not rechaza(bd, "UPDATE envios_invitacion SET estado = 'enviado', enviado_en = now(), "
                           "id_mensaje_meta = 'wamid.prueba' WHERE id = %s", (envio,))


def test_la_aplicacion_puede_registrar_envios(bd, escenario):
    e = escenario
    bd.execute("SET LOCAL ROLE chatbot_aplicacion")  # permisos por defecto de tablas nuevas
    assert not rechaza(bd, INVITAR_INSCRITO, (e["grupos"]["grupo_estudiantes"], e["inscripcion"], e["coordinador"]))


# --- Planillas -----------------------------------------------------------------------------------


def test_cada_importacion_dice_que_planilla_es_y_por_que_se_rechaza_una_fila(bd, escenario):
    e = escenario
    assert rechaza(bd, "INSERT INTO importaciones_planilla (tipo, nombre_archivo, hash_archivo, usuario_id) "
                       "VALUES ('otra', 'interesados.xlsx', %s, %s)", ("a" * 64, e["coordinador"]))
    importacion = bd.execute(
        "INSERT INTO importaciones_planilla (tipo, nombre_archivo, hash_archivo, usuario_id) "
        "VALUES ('interesados', 'interesados.xlsx', %s, %s) RETURNING id", ("a" * 64, e["coordinador"]),
    ).fetchone()[0]
    detalle = "INSERT INTO importaciones_detalle (importacion_id, fila, resultado, motivo) VALUES (%s, %s, %s, %s)"
    assert rechaza(bd, detalle, (importacion, 2, "conflicto", None))
    assert not rechaza(bd, detalle, (importacion, 2, "conflicto", "La fila tiene la versión 1 y la base la 2"))
    assert rechaza(bd, detalle, (importacion, 2, "aceptada", None))  # misma fila dos veces
