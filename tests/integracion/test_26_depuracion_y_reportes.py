"""Migración 26: depuración del chat, vistas de reporte e índices."""

import pytest

from tests.integracion.conftest import rechaza

HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"


def persona(bd, telefono="+59100000026"):
    return bd.execute("INSERT INTO interesados (nombres, telefono, canal_origen) VALUES ('Persona', %s, 'web') "
                      "RETURNING id", (telefono,)).fetchone()[0]


def convocatoria(bd):
    return bd.execute("SELECT id, programa_id FROM convocatorias ORDER BY id LIMIT 1").fetchone()


# --- Depuración ----------------------------------------------------------------------------------


@pytest.fixture
def charla(bd):
    """Una conversación de hace 40 días con una persona registrada y otra de hoy."""
    id_persona = persona(bd)
    vieja = bd.execute(
        "INSERT INTO conversaciones (canal, identificador_externo, interesado_id, iniciada_en, ultimo_mensaje_en) "
        "VALUES ('web', 'sesion-vieja-26', %s, now() - interval '40 days', now() - interval '40 days') RETURNING id",
        (id_persona,)).fetchone()[0]
    nueva = bd.execute("INSERT INTO conversaciones (canal, identificador_externo) VALUES ('web', 'sesion-nueva-26') "
                       "RETURNING id").fetchone()[0]
    mensaje = ("INSERT INTO mensajes (conversacion_id, direccion, texto, temas, estado_respuesta, valoracion, "
               "comentario_valoracion, id_externo, creado_en) VALUES (%s, 'saliente', 'Hola, soy Persona', "
               "'{precio}', 'respondida', 'incorrecta', 'Faltó el precio', %s, %s) RETURNING id")
    viejo = bd.execute(mensaje, (vieja, "wamid.viejo", "2000-01-01")).fetchone()[0]
    reciente = bd.execute(mensaje, (nueva, "wamid.nuevo", "now")).fetchone()[0]
    bd.execute("UPDATE mensajes SET creado_en = now() - interval '40 days' WHERE id = %s", (viejo,))
    return {"persona": id_persona, "vieja": vieja, "nueva": nueva, "viejo": viejo, "reciente": reciente}


def test_la_depuracion_borra_lo_que_identifica_y_deja_las_metricas(bd, charla):
    bd.execute("CALL depurar_conversaciones()")
    assert bd.execute(
        "SELECT texto, comentario_valoracion, id_externo, depurado_en IS NOT NULL, temas, estado_respuesta, valoracion "
        "FROM mensajes WHERE id = %s", (charla["viejo"],)
    ).fetchone() == (None, None, None, True, ["precio"], "respondida", "incorrecta")
    assert bd.execute(
        "SELECT identificador_externo, interesado_id, cerrada_en IS NOT NULL, depurada_en IS NOT NULL "
        "FROM conversaciones WHERE id = %s", (charla["vieja"],)
    ).fetchone() == (None, None, True, True)
    # Los datos que la persona dejó en interesados no se tocan: son su registro.
    assert bd.execute("SELECT count(*) FROM interesados WHERE id = %s", (charla["persona"],)).fetchone() == (1,)


def test_la_depuracion_no_toca_lo_reciente(bd, charla):
    bd.execute("CALL depurar_conversaciones()")
    assert bd.execute("SELECT texto FROM mensajes WHERE id = %s", (charla["reciente"],)).fetchone() == ("Hola, soy Persona",)
    assert bd.execute("SELECT depurada_en FROM conversaciones WHERE id = %s", (charla["nueva"],)).fetchone() == (None,)


def test_depurar_dos_veces_no_cambia_nada(bd, charla):
    bd.execute("CALL depurar_conversaciones()")
    antes = bd.execute("SELECT depurado_en FROM mensajes WHERE id = %s", (charla["viejo"],)).fetchone()
    bd.execute("CALL depurar_conversaciones()")
    assert bd.execute("SELECT depurado_en FROM mensajes WHERE id = %s", (charla["viejo"],)).fetchone() == antes


def test_una_conversacion_depurada_no_queda_unida_a_la_persona(bd, charla):
    assert rechaza(bd, "UPDATE conversaciones SET cerrada_en = now(), identificador_externo = NULL, "
                       "depurada_en = now() WHERE id = %s", (charla["vieja"],))


def test_la_aplicacion_puede_depurar(bd, charla):
    bd.execute("SET LOCAL ROLE chatbot_aplicacion")
    assert not rechaza(bd, "CALL depurar_conversaciones()")


# --- Reporte de seguimiento ------------------------------------------------------------------------


def test_el_reporte_incluye_intereses_actuales_futuros_e_inscritos_sin_interes(bd):
    id_conv, id_programa = convocatoria(bd)
    con_interes, futura, solo_inscrita = (persona(bd, f"+5910000002{n}") for n in (1, 2, 3))
    bd.execute("INSERT INTO intereses (interesado_id, convocatoria_id) VALUES (%s, %s)", (con_interes, id_conv))
    bd.execute("INSERT INTO intereses (interesado_id, programa_futuro_id) VALUES (%s, %s)", (futura, id_programa))
    coordinador = bd.execute(
        "INSERT INTO usuarios (nombre, correo, hash_contrasena, rol_id) VALUES ('Coordinación', 'c26@ucb.edu.bo', %s, "
        "(SELECT id FROM roles WHERE codigo = 'coordinador')) RETURNING id", (HASH,)).fetchone()[0]
    bd.execute("INSERT INTO inscripciones (interesado_id, convocatoria_id, perfil_id, confirmado_por) "
               "VALUES (%s, %s, (SELECT id FROM perfiles_postulante WHERE codigo = 'alumni'), %s)",
               (solo_inscrita, id_conv, coordinador))
    filas = {f[0]: f[1:] for f in bd.execute(
        "SELECT interesado_id, interes_en, estado_interes, estado_inscripcion, perfil, revision_interesado "
        "FROM reporte_seguimiento WHERE interesado_id IN (%s, %s, %s)", (con_interes, futura, solo_inscrita))}
    assert filas[con_interes] == ("actual", "nuevo", "sin_confirmar", None, 1)
    assert filas[futura] == ("futura", "nuevo", "no_aplica", None, 1)
    assert filas[solo_inscrita] == ("actual", None, "confirmada", "Alumni UCB", 1)


# --- Invitaciones enviables ------------------------------------------------------------------------


def test_solo_se_envia_con_inscripcion_vigente_grupo_activo_y_consentimiento(bd):
    id_conv, _ = convocatoria(bd)
    id_persona = persona(bd)
    coordinador = bd.execute(
        "INSERT INTO usuarios (nombre, correo, hash_contrasena, rol_id) VALUES ('Coordinación', 'c26b@ucb.edu.bo', %s, "
        "(SELECT id FROM roles WHERE codigo = 'coordinador')) RETURNING id", (HASH,)).fetchone()[0]
    inscripcion = bd.execute(
        "INSERT INTO inscripciones (interesado_id, convocatoria_id, perfil_id, confirmado_por) "
        "VALUES (%s, %s, (SELECT id FROM perfiles_postulante WHERE codigo = 'alumni'), %s) RETURNING id",
        (id_persona, id_conv, coordinador)).fetchone()[0]
    # Migración 29: el grupo debe ser una invitación de WhatsApp con código de 10 a 64 caracteres.
    grupo = bd.execute("INSERT INTO enlaces (convocatoria_id, tipo, url) VALUES (%s, 'grupo_estudiantes', "
                       "'https://chat.whatsapp.com/PruebaGrupo26') RETURNING id", (id_conv,)).fetchone()[0]
    envio = bd.execute("INSERT INTO envios_invitacion (convocatoria_id, inscripcion_id, enlace_id) "
                       "VALUES (%s, %s, %s) RETURNING id", (id_conv, inscripcion, grupo)).fetchone()[0]

    def enviable():
        return bd.execute("SELECT count(*) FROM invitaciones_enviables WHERE id = %s", (envio,)).fetchone()[0] == 1

    assert not enviable()  # todavía no aceptó que le escriban
    bd.execute("INSERT INTO consentimientos_contacto (interesado_id, finalidad, origen) "
               "VALUES (%s, 'invitacion_grupo', 'panel')", (id_persona,))
    assert enviable()
    bd.execute("UPDATE enlaces SET vigente = false WHERE id = %s", (grupo,))
    assert not enviable()
    bd.execute("UPDATE enlaces SET vigente = true WHERE id = %s", (grupo,))
    bd.execute("UPDATE inscripciones SET retirada_en = now() WHERE id = %s", (inscripcion,))
    assert not enviable()


# --- Índices -------------------------------------------------------------------------------------


def test_el_nombre_del_programa_es_unico_sin_importar_mayusculas_ni_espacios(bd):
    nombre, tipo, departamento = bd.execute(
        "SELECT nombre, tipo_programa_id, departamento_id FROM programas ORDER BY id LIMIT 1").fetchone()
    assert rechaza(bd, "INSERT INTO programas (nombre, tipo_programa_id, departamento_id) VALUES (%s, %s, %s)",
                   (f" {nombre.upper()} ", tipo, departamento))
