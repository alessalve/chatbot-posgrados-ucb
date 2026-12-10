"""Migración 22: catálogos con id, tipos de contacto y permisos por rol."""

import pytest

from tests.integracion.conftest import rechaza

CATALOGOS = ["tipos_programa", "tipos_contenido_academico", "perfiles_postulante", "roles",
             "tipos_contacto", "permisos"]


@pytest.mark.parametrize("catalogo", CATALOGOS)
def test_cada_catalogo_tiene_id_y_codigo_unico(bd, catalogo):
    clave = bd.execute(
        "SELECT a.attname FROM pg_index i JOIN pg_attribute a "
        "ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
        "WHERE i.indrelid = %s::regclass AND i.indisprimary", (catalogo,)
    ).fetchall()
    assert clave == [("id",)]
    codigo = bd.execute(f"SELECT codigo FROM {catalogo} LIMIT 1").fetchone()[0]
    assert rechaza(bd, f"INSERT INTO {catalogo} (codigo, nombre) VALUES (%s, 'Repetido')"
                   if catalogo != "permisos" else
                   "INSERT INTO permisos (codigo, descripcion) VALUES (%s, 'Repetido')", (codigo,))


@pytest.mark.parametrize("codigo", ["Con_Mayuscula", "con espacio", "1_numero", ""])
def test_el_codigo_sigue_un_formato(bd, codigo):
    assert rechaza(bd, "INSERT INTO tipos_contacto (codigo, nombre) VALUES (%s, 'Prueba')", (codigo,))


def test_los_ids_siguen_un_orden_fijo(bd):
    # Una base nueva y la de desarrollo obtienen los mismos ids.
    assert bd.execute("SELECT codigo FROM tipos_programa ORDER BY id").fetchall() == [
        ("diplomado",), ("especialidad",), ("maestria",), ("doctorado",)]
    assert bd.execute("SELECT codigo FROM perfiles_postulante ORDER BY id").fetchall() == bd.execute(
        "SELECT codigo FROM perfiles_postulante ORDER BY orden").fetchall()


def test_las_referencias_apuntan_al_id(bd):
    viejas = bd.execute(
        "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public' "
        "AND (table_name, column_name) IN (('programas', 'tipo'), ('contenidos_academicos', 'tipo'), "
        "('conversaciones', 'perfil'), ('intereses', 'perfil'), ('inscripciones', 'perfil'), "
        "('descuentos', 'perfil'), ('asignaciones', 'rol'), ('contactos_institucionales', 'tema'))"
    ).fetchall()
    assert viejas == []
    assert bd.execute(
        "SELECT count(*) FROM programas p JOIN tipos_programa t ON t.id = p.tipo_programa_id"
    ).fetchone()[0] == bd.execute("SELECT count(*) FROM programas").fetchone()[0]


def test_los_contactos_de_titulacion_conservan_su_tipo(bd):
    assert bd.execute(
        "SELECT count(*) FROM contactos_institucionales c JOIN tipos_contacto t ON t.id = c.tipo_contacto_id "
        "WHERE t.codigo <> 'titulacion'"
    ).fetchone()[0] == 0
    assert bd.execute("SELECT codigo FROM tipos_contacto ORDER BY id").fetchall() == [
        ("titulacion",), ("administrativo",)]


def permisos_de(bd, rol):
    return {f[0] for f in bd.execute(
        "SELECT p.codigo FROM roles_permisos rp JOIN roles r ON r.id = rp.rol_id "
        "JOIN permisos p ON p.id = rp.permiso_id WHERE r.codigo = %s", (rol,)
    )}


def test_permisos_por_rol(bd):
    assert permisos_de(bd, "administrador") == {"gestionar_usuarios"}
    coordinador = permisos_de(bd, "coordinador")
    assert "gestionar_usuarios" not in coordinador
    assert {"gestionar_asignaciones", "gestionar_configuracion", "confirmar_inscripciones"} <= coordinador
    assert {"ver_interesados", "confirmar_inscripciones"} <= permisos_de(bd, "responsable_academico")
    assert bd.execute("SELECT to_regclass('permisos_roles')").fetchone()[0] is None


@pytest.mark.parametrize("tabla", ["tipos_contacto", "permisos", "roles_permisos", "tipos_programa", "roles"])
def test_la_aplicacion_solo_lee_los_catalogos(bd, tabla):
    assert bd.execute(
        "SELECT has_table_privilege('chatbot_aplicacion', %s, 'SELECT'), "
        "has_table_privilege('chatbot_aplicacion', %s, 'INSERT'), "
        "has_table_privilege('chatbot_aplicacion', %s, 'UPDATE')", (tabla, tabla, tabla)
    ).fetchone() == (True, False, False)
