"""Migración 25: personas, consentimiento, envíos y revisión."""

import pytest

from tests.integracion.conftest import rechaza


def columnas(bd, tabla):
    return {f[0] for f in bd.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = %s", (tabla,))}


def persona(bd, telefono="+59100000099"):
    return bd.execute("INSERT INTO interesados (nombres, telefono, canal_origen) VALUES ('Persona', %s, 'web') "
                      "RETURNING id", (telefono,)).fetchone()[0]


# --- Revisión: el control de edición simultánea --------------------------------------------------


@pytest.mark.parametrize(("tabla", "cambio"), [
    ("convocatorias", "horario_general = 'Otro horario'"),
    ("interesados", "apellidos = 'Apellido'"),
    ("intereses", "notas = 'Llamar el lunes'"),
])
def test_la_revision_sube_sola_al_editar(bd, tabla, cambio):
    if tabla != "convocatorias":
        id_persona = persona(bd)
        bd.execute("INSERT INTO intereses (interesado_id, convocatoria_id) "
                   "SELECT %s, id FROM convocatorias LIMIT 1", (id_persona,))
    id_, antes = bd.execute(f"SELECT id, revision FROM {tabla} ORDER BY id DESC LIMIT 1").fetchone()
    bd.execute(f"UPDATE {tabla} SET {cambio} WHERE id = %s", (id_,))
    assert bd.execute(f"SELECT revision FROM {tabla} WHERE id = %s", (id_,)).fetchone()[0] == antes + 1


def test_guardar_sobre_una_revision_vieja_no_cambia_nada(bd):
    # Así lo usará el panel: si otra persona guardó antes, no se actualiza ninguna fila.
    id_ = persona(bd)
    guardar = "UPDATE interesados SET apellidos = %s WHERE id = %s AND revision = 1"
    assert bd.execute(guardar, ("Primero", id_)).rowcount == 1
    assert bd.execute(guardar, ("Segundo", id_)).rowcount == 0
    assert bd.execute("SELECT apellidos FROM interesados WHERE id = %s", (id_,)).fetchone() == ("Primero",)


def test_actualizado_en_lo_mantiene_la_base(bd):
    id_ = persona(bd)
    bd.execute("UPDATE interesados SET actualizado_en = '2000-01-01', apellidos = 'X' WHERE id = %s", (id_,))
    assert bd.execute("SELECT actualizado_en > '2000-01-01' FROM interesados WHERE id = %s", (id_,)).fetchone() == (True,)


@pytest.mark.parametrize("tabla", ["inscripciones", "usuarios"])
def test_sin_revision_donde_edita_una_sola_persona(bd, tabla):
    assert not {"version", "revision"} & columnas(bd, tabla)


# --- Interesados y consentimiento ---------------------------------------------------------------


def test_columnas_nuevas_y_quitadas_de_interesados(bd):
    cols = columnas(bd, "interesados")
    assert {"correo", "departamento_residencia", "revision"} <= cols
    assert not {"condicion", "datos_entregados_en", "version"} & cols


def test_quien_ya_dejo_sus_datos_tiene_el_consentimiento_de_seguimiento(bd):
    # Los interesados cargados antes de la 25 reciben el consentimiento con la fecha en
    # que dejaron sus datos.
    sin = bd.execute(
        "SELECT count(*) FROM interesados i WHERE canal_origen IN ('web', 'whatsapp') AND NOT EXISTS ("
        "SELECT 1 FROM consentimientos_contacto c WHERE c.interesado_id = i.id AND c.finalidad = 'seguimiento')"
    ).fetchone()[0]
    assert sin == 0


@pytest.mark.parametrize(("finalidad", "origen", "rechazado"), [
    ("seguimiento", "chat", False), ("invitacion_grupo", "panel", False),
    ("publicidad", "chat", True), ("seguimiento", "correo", True),
])
def test_finalidades_y_origenes_del_consentimiento(bd, finalidad, origen, rechazado):
    assert rechaza(bd, "INSERT INTO consentimientos_contacto (interesado_id, finalidad, origen) VALUES (%s, %s, %s)",
                   (persona(bd), finalidad, origen)) == rechazado


def test_un_consentimiento_por_finalidad_y_retiro_posterior(bd):
    id_ = persona(bd)
    insertar = "INSERT INTO consentimientos_contacto (interesado_id, finalidad, origen) VALUES (%s, 'seguimiento', 'chat')"
    bd.execute(insertar, (id_,))
    assert rechaza(bd, insertar, (id_,))
    assert rechaza(bd, "UPDATE consentimientos_contacto SET retirado_en = otorgado_en - interval '1 day' "
                       "WHERE interesado_id = %s", (id_,))


def test_borrar_a_la_persona_borra_su_consentimiento(bd):
    id_ = persona(bd)
    bd.execute("INSERT INTO consentimientos_contacto (interesado_id, finalidad, origen) VALUES (%s, 'seguimiento', 'chat')", (id_,))
    bd.execute("DELETE FROM interesados WHERE id = %s", (id_,))
    assert bd.execute("SELECT count(*) FROM consentimientos_contacto WHERE interesado_id = %s", (id_,)).fetchone()[0] == 0


# --- Convocatorias -------------------------------------------------------------------------------


def test_convocatorias_sin_copiada_de_y_con_revision(bd):
    cols = columnas(bd, "convocatorias")
    assert "revision" in cols and not {"version", "copiada_de_id"} & cols


@pytest.mark.parametrize("tabla", ["consentimientos_contacto", "envios_invitacion"])
def test_la_aplicacion_usa_las_tablas_nuevas(bd, tabla):
    assert bd.execute(
        "SELECT has_table_privilege('chatbot_aplicacion', %s, 'INSERT'), "
        "has_table_privilege('chatbot_aplicacion', %s, 'UPDATE')", (tabla, tabla)
    ).fetchone() == (True, True)
