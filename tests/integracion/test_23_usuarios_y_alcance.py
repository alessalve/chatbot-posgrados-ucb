"""Migración 23: usuarios con rol, contactos académicos como referencias y alcance."""

import pytest

from contextlib import nullcontext

from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from tests.integracion.conftest import rechaza

HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"  # forma de un hash Argon2id, ficticio
SISTEMAS = "Ingeniería de Sistemas"


def usuario(bd, rol, nombre="Persona de prueba", **datos):
    columnas = ", ".join(["nombre", "rol_id", *datos])
    valores = ", ".join(["%s", "(SELECT id FROM roles WHERE codigo = %s)", *["%s"] * len(datos)])
    return bd.execute(f"INSERT INTO usuarios ({columnas}) VALUES ({valores}) RETURNING id",
                      (nombre, rol, *datos.values())).fetchone()[0]


def programa(bd, nombre):
    return bd.execute("SELECT id FROM programas WHERE nombre = %s", (nombre,)).fetchone()[0]


def programas_de(bd, usuario_id):
    return {f[0] for f in bd.execute(
        "SELECT p.nombre FROM alcance_programas a JOIN programas p ON p.id = a.programa_id "
        "WHERE a.usuario_id = %s", (usuario_id,))}


# --- Los contactos cargados pasaron a ser usuarios -------------------------------------------


def test_el_coordinador_y_los_responsables_son_usuarios_sin_acceso(bd):
    filas = bd.execute(
        "SELECT u.nombre, r.codigo, u.correo IS NULL, u.hash_contrasena IS NULL "
        "FROM usuarios u JOIN roles r ON r.id = u.rol_id ORDER BY u.nombre"
    ).fetchall()
    assert filas == [
        ("Gabriela Muñoz Pacheco", "responsable_academico", True, True),
        ("Willman García", "coordinador", True, True),
        ("Yanina Galaburda", "responsable_academico", True, True),
    ]


def test_ya_no_hay_contactos_copiados(bd):
    copiados = bd.execute(
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' "
        "AND column_name IN ('coordinador_nombre', 'coordinador_telefono', "
        "'responsable_academico_nombre', 'responsable_academico_telefono')"
        "AND table_name IN ('departamentos', 'carreras')"
    ).fetchone()[0]
    assert copiados == 0


def test_contacto_de_cada_programa(bd):
    filas = dict(bd.execute(
        "SELECT p.nombre, k.responsable_nombre FROM contactos_academicos k "
        "JOIN programas p ON p.id = k.programa_id"
    ).fetchall())
    assert filas["Diplomado en Ciberseguridad de Desarrollo y Operaciones"] == "Yanina Galaburda"
    assert filas["Diplomado en Automatización y Robótica Industrial"] == "Gabriela Muñoz Pacheco"
    coordinadores = {f[0] for f in bd.execute("SELECT coordinador_nombre FROM contactos_academicos")}
    assert coordinadores == {"Willman García"}


def test_el_contacto_general_es_el_coordinador(bd):
    # Lo usa el chat cuando todavía no se eligió un programa.
    contacto = OfertaPostgres(lambda: nullcontext(bd)).contacto_general()
    assert contacto.nombre == "Willman García"
    bd.execute("UPDATE usuarios SET activo = false WHERE nombre = 'Willman García'")
    assert OfertaPostgres(lambda: nullcontext(bd)).contacto_general() is None


# --- Usuarios --------------------------------------------------------------------------------


def test_una_contrasena_exige_correo_de_inicio_de_sesion(bd):
    assert rechaza(bd, "INSERT INTO usuarios (nombre, hash_contrasena, rol_id) VALUES ('X', %s, 1)", (HASH,))
    assert not rechaza(bd, "INSERT INTO usuarios (nombre, correo, hash_contrasena, rol_id) "
                           "VALUES ('X', 'x@ejemplo.test', %s, 1)", (HASH,))


@pytest.mark.parametrize(("columna", "valor"), [
    ("telefono_publico", "70000000"), ("telefono_publico", "+591 7000 0000"),
    ("correo_publico", "sin-arroba"), ("correo", "dos@@ejemplo.test"),
])
def test_formato_de_los_datos_del_usuario(bd, columna, valor):
    assert rechaza(bd, f"INSERT INTO usuarios (nombre, rol_id, {columna}) VALUES ('X', 1, %s)", (valor,))


def test_el_nombre_no_puede_estar_vacio(bd):
    assert rechaza(bd, "INSERT INTO usuarios (nombre, rol_id) VALUES ('   ', 1)")


def test_el_correo_de_inicio_de_sesion_nunca_es_el_contacto(bd):
    yanina = bd.execute("SELECT responsable_academico_id FROM carreras WHERE nombre = %s", (SISTEMAS,)).fetchone()[0]
    bd.execute("UPDATE usuarios SET correo = 'acceso@ejemplo.test', correo_publico = 'publico@ejemplo.test' "
               "WHERE id = %s", (yanina,))
    correos = {f[0] for f in bd.execute("SELECT responsable_correo FROM contactos_academicos")}
    assert "acceso@ejemplo.test" not in correos
    assert "publico@ejemplo.test" in correos


def test_el_buzon_de_la_coordinacion_reemplaza_al_correo_del_coordinador(bd):
    bd.execute("UPDATE usuarios SET correo_publico = 'persona@ejemplo.test' "
               "WHERE id = (SELECT coordinador_id FROM departamentos LIMIT 1)")
    assert {f[0] for f in bd.execute("SELECT coordinador_correo FROM contactos_academicos")} == {"persona@ejemplo.test"}
    bd.execute("UPDATE departamentos SET correo_coordinacion = 'coordinacion@ejemplo.test'")
    assert {f[0] for f in bd.execute("SELECT coordinador_correo FROM contactos_academicos")} == {
        "coordinacion@ejemplo.test"}


def test_un_usuario_desactivado_deja_de_ser_contacto(bd):
    bd.execute("UPDATE usuarios SET activo = false WHERE nombre = 'Yanina Galaburda'")
    assert bd.execute(
        "SELECT responsable_nombre FROM contactos_academicos k JOIN programas p ON p.id = k.programa_id "
        "WHERE p.nombre = 'Diplomado en Ciberseguridad de Desarrollo y Operaciones'"
    ).fetchone() == (None,)


# --- Cada referencia exige su rol ------------------------------------------------------------


def test_el_coordinador_debe_tener_el_rol_de_coordinador(bd):
    responsable = usuario(bd, "responsable_academico")
    assert rechaza(bd, "UPDATE departamentos SET coordinador_id = %s", (responsable,))
    assert not rechaza(bd, "UPDATE departamentos SET coordinador_id = %s", (usuario(bd, "coordinador"),))


def test_el_responsable_de_la_carrera_debe_tener_su_rol(bd):
    administrador = usuario(bd, "administrador")
    assert rechaza(bd, "UPDATE carreras SET responsable_academico_id = %s WHERE nombre = %s",
                   (administrador, SISTEMAS))


def test_solo_se_asigna_un_programa_a_un_responsable(bd):
    ciencia = programa(bd, "Diplomado en Ciencia de Datos y Machine Learning")
    insertar = "INSERT INTO asignaciones (usuario_id, programa_id) VALUES (%s, %s)"
    assert rechaza(bd, insertar, (usuario(bd, "coordinador"), ciencia))
    responsable = usuario(bd, "responsable_academico")
    assert not rechaza(bd, insertar, (responsable, ciencia))
    assert rechaza(bd, insertar, (responsable, ciencia))  # no se repite


# --- Alcance en el panel ---------------------------------------------------------------------


def test_el_coordinador_ve_todos_los_programas_del_departamento(bd):
    willman = bd.execute("SELECT coordinador_id FROM departamentos LIMIT 1").fetchone()[0]
    todos = {f[0] for f in bd.execute("SELECT nombre FROM programas")}
    assert programas_de(bd, willman) == todos


def test_el_responsable_ve_su_carrera_y_lo_asignado(bd):
    gabriela = bd.execute(
        "SELECT responsable_academico_id FROM carreras WHERE nombre = 'Ingeniería Mecatrónica'").fetchone()[0]
    assert programas_de(bd, gabriela) == {"Diplomado en Automatización y Robótica Industrial"}
    ciencia = programa(bd, "Diplomado en Ciencia de Datos y Machine Learning")
    bd.execute("INSERT INTO asignaciones (usuario_id, programa_id) VALUES (%s, %s)", (gabriela, ciencia))
    assert programas_de(bd, gabriela) == {"Diplomado en Automatización y Robótica Industrial",
                                          "Diplomado en Ciencia de Datos y Machine Learning"}
    bd.execute("UPDATE usuarios SET activo = false WHERE id = %s", (gabriela,))
    assert programas_de(bd, gabriela) == set()


# --- Privilegios de la aplicación ------------------------------------------------------------


@pytest.mark.parametrize("vista", ["alcance_programas", "contactos_academicos"])
def test_las_vistas_solo_se_leen(bd, vista):
    assert bd.execute(
        "SELECT has_table_privilege('chatbot_aplicacion', %s, 'SELECT'), "
        "has_table_privilege('chatbot_aplicacion', %s, 'INSERT'), "
        "has_table_privilege('chatbot_aplicacion', %s, 'UPDATE')", (vista, vista, vista)
    ).fetchone() == (True, False, False)
