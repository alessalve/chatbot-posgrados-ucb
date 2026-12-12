"""Restricciones de la migración 09: inscripciones e invitaciones.

Las tablas de importación de planillas, también de la 09, se eliminaron en la migración 21."""

import pytest

from tests.integracion.conftest import rechaza

HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"


@pytest.fixture
def escenario(bd):
    """Coordinador, una persona inscrita en la V5, el grupo de la V5 y el de otra versión.

    Desde la migración 13 solo hay grupos de estudiantes: el de docentes se retiró."""
    convocatoria = bd.execute("SELECT id FROM convocatorias LIMIT 1").fetchone()[0]
    coordinador = bd.execute(
        "INSERT INTO usuarios (nombre, correo, hash_contrasena, rol_id) "
        "VALUES ('Coordinación', 'coordinacion@ejemplo.test', %s, "
        "(SELECT id FROM roles WHERE codigo = 'coordinador')) RETURNING id", (HASH,),
    ).fetchone()[0]
    persona = bd.execute(
        "INSERT INTO interesados (nombres, telefono, canal_origen) VALUES ('Persona', '+59100000002', 'web') RETURNING id"
    ).fetchone()[0]
    inscripcion = bd.execute(
        "INSERT INTO inscripciones (interesado_id, convocatoria_id, perfil_id, confirmado_por) "
        "VALUES (%s, %s, (SELECT id FROM perfiles_postulante WHERE codigo = 'alumni'), %s) RETURNING id", (persona, convocatoria, coordinador),
    ).fetchone()[0]
    otra = bd.execute("SELECT id FROM convocatorias WHERE id <> %s LIMIT 1", (convocatoria,)).fetchone()[0]
    grupos = {
        nombre: bd.execute(
            "INSERT INTO enlaces (convocatoria_id, tipo, url) VALUES (%s, 'grupo_estudiantes', %s) RETURNING id",
            # Migración 29: el código de invitación es alfanumérico (10 a 64), sin «_».
            (id_convocatoria, f"https://chat.whatsapp.com/Prueba{nombre.replace('_', '')}"),
        ).fetchone()[0]
        for nombre, id_convocatoria in (("grupo_estudiantes", convocatoria), ("otra_version", otra))
    }
    return {"coordinador": coordinador, "persona": persona, "inscripcion": inscripcion, "grupos": grupos,
            "convocatoria": convocatoria}


# Migración 25: el envío guarda la convocatoria, y dos FK compuestas garantizan que la
# inscripción y el grupo sean de esa misma convocatoria. Ya no guarda quién lo pidió.
INVITAR = "INSERT INTO envios_invitacion (convocatoria_id, inscripcion_id, enlace_id) VALUES (%s, %s, %s)"


def invitar(e, grupo="grupo_estudiantes", convocatoria=None):
    return INVITAR, (convocatoria or e["convocatoria"], e["inscripcion"], e["grupos"][grupo])


# --- Inscripciones ---------------------------------------------------------------------------


def test_una_inscripcion_vigente_por_persona_y_convocatoria(bd, escenario):
    e = escenario
    insertar = ("INSERT INTO inscripciones (interesado_id, convocatoria_id, perfil_id, confirmado_por) "
                "VALUES (%s, %s, (SELECT id FROM perfiles_postulante WHERE codigo = 'alumni'), %s)")
    assert rechaza(bd, insertar, (e["persona"], e["convocatoria"], e["coordinador"]))
    bd.execute("UPDATE inscripciones SET retirada_en = now() WHERE id = %s", (e["inscripcion"],))
    assert not rechaza(bd, insertar, (e["persona"], e["convocatoria"], e["coordinador"]))


def test_la_inscripcion_exige_perfil_y_quien_la_confirmo(bd, escenario):
    e = escenario
    assert rechaza(bd, "INSERT INTO inscripciones (interesado_id, convocatoria_id, confirmado_por) VALUES (%s, %s, %s)",
                   (e["persona"], e["convocatoria"], e["coordinador"]))
    assert rechaza(bd, "INSERT INTO inscripciones (interesado_id, convocatoria_id, perfil_id) VALUES (%s, %s, (SELECT id FROM perfiles_postulante WHERE codigo = 'alumni'))",
                   (e["persona"], e["convocatoria"]))


# --- Invitaciones ---------------------------------------------------------------------------


def test_invitar_a_un_inscrito_a_su_grupo(bd, escenario):
    assert not rechaza(bd, *invitar(escenario))


def test_un_inscrito_no_va_al_grupo_de_otra_version(bd, escenario):
    e = escenario
    assert rechaza(bd, *invitar(e, grupo="otra_version"))  # el grupo no es de su convocatoria
    otra = bd.execute("SELECT convocatoria_id FROM enlaces WHERE id = %s", (e["grupos"]["otra_version"],)).fetchone()[0]
    assert rechaza(bd, *invitar(e, grupo="otra_version", convocatoria=otra))  # la inscripción no es de esa


def test_un_inscrito_retirado_no_bloquea_el_registro_del_envio(bd, escenario):
    # Que la inscripción siga vigente no puede ser una FK: se comprueba justo antes de
    # enviar (vista invitaciones_enviables, migración 26). Si se retiró, el envío se cancela.
    e = escenario
    bd.execute("UPDATE inscripciones SET retirada_en = now() WHERE id = %s", (e["inscripcion"],))
    envio = bd.execute(INVITAR + " RETURNING id", invitar(e)[1]).fetchone()[0]
    assert not rechaza(bd, "UPDATE envios_invitacion SET estado = 'cancelado' WHERE id = %s", (envio,))


def test_la_invitacion_exige_una_inscripcion(bd, escenario):
    e = escenario
    assert rechaza(bd, "INSERT INTO envios_invitacion (convocatoria_id, enlace_id) VALUES (%s, %s)",
                   (e["convocatoria"], e["grupos"]["grupo_estudiantes"]))


def test_nadie_recibe_dos_veces_la_misma_invitacion_pero_un_fallo_se_reintenta(bd, escenario):
    consulta, datos = invitar(escenario)
    envio = bd.execute(consulta + " RETURNING id", datos).fetchone()[0]
    assert rechaza(bd, consulta, datos)
    bd.execute("UPDATE envios_invitacion SET estado = 'en_proceso' WHERE id = %s", (envio,))
    assert rechaza(bd, consulta, datos)  # ya lo tomó un proceso de envío
    bd.execute("UPDATE envios_invitacion SET estado = 'fallido', detalle_error = 'Número sin WhatsApp' WHERE id = %s", (envio,))
    assert not rechaza(bd, consulta, datos)


def test_estado_enviado_exige_fecha_e_id_de_meta(bd, escenario):
    consulta, datos = invitar(escenario)
    envio = bd.execute(consulta + " RETURNING id", datos).fetchone()[0]
    assert rechaza(bd, "UPDATE envios_invitacion SET estado = 'enviado' WHERE id = %s", (envio,))
    assert rechaza(bd, "UPDATE envios_invitacion SET estado = 'fallido' WHERE id = %s", (envio,))
    assert not rechaza(bd, "UPDATE envios_invitacion SET estado = 'enviado', enviado_en = now(), "
                           "id_mensaje_meta = 'wamid.prueba' WHERE id = %s", (envio,))


def test_la_aplicacion_puede_registrar_envios(bd, escenario):
    bd.execute("SET LOCAL ROLE chatbot_aplicacion")
    assert not rechaza(bd, *invitar(escenario))


# --- Planillas -----------------------------------------------------------------------------------


# Las pruebas de importaciones_planilla e importaciones_detalle se quitaron con las
# tablas (migración 21): una importación muestra su resultado en pantalla.
