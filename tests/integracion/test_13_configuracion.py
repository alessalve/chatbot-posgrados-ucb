"""Migración 13 y cargas 05–07: información académica y configuración institucional."""

import pytest

from tests.integracion.conftest import rechaza


# --- Pagos (el plan al contado calculado se quitó en la migración 20) -------------------------------------------------------------------------------


def test_un_solo_plan_por_version_y_siempre_a_credito(bd):
    convocatoria = bd.execute("SELECT convocatoria_id FROM planes_pago LIMIT 1").fetchone()[0]
    insertar = ("INSERT INTO planes_pago (convocatoria_id, nombre, monto_total, pago_inicial, "
                "cantidad_cuotas, monto_cuota) VALUES (%s, %s, %s, %s, %s, %s)")
    assert rechaza(bd, insertar, (convocatoria, "Otro", 1000, 200, 4, 200))
    bd.execute("DELETE FROM planes_pago WHERE convocatoria_id = %s", (convocatoria,))
    assert rechaza(bd, insertar, (convocatoria, "Contado", 1000, 1000, 0, None))
    assert not rechaza(bd, insertar, (convocatoria, "Al crédito", 1000, 200, 4, 200))


@pytest.mark.parametrize(
    ("total", "inicial", "cuotas", "cuota", "rechazado"),
    [
        (4300, None, None, None, False),  # migración 24: solo el precio total
        (4300, 1000, 4, 825, False),
        (4300, 1000, 4, 800, True),  # el total no cuadra
        (4300, 1000, None, None, True),  # pago inicial sin cuotas: los tres o ninguno
        ("NaN", None, None, None, True),  # el dominio «monto» rechaza NaN
        (0, None, None, None, True),
    ],
)
def test_reglas_del_plan_de_pago(bd, total, inicial, cuotas, cuota, rechazado):
    convocatoria = bd.execute("SELECT convocatoria_id FROM planes_pago LIMIT 1").fetchone()[0]
    bd.execute("DELETE FROM planes_pago WHERE convocatoria_id = %s", (convocatoria,))
    assert rechaza(bd, "INSERT INTO planes_pago (convocatoria_id, monto_total, pago_inicial, cantidad_cuotas, "
                       "monto_cuota) VALUES (%s, %s, %s, %s, %s)",
                   (convocatoria, total, inicial, cuotas, cuota)) == rechazado


def test_el_pago_al_contado_es_para_todos_los_perfiles(bd):
    # Migración 24: «para todos» es no tener perfil.
    assert bd.execute("SELECT perfil_id FROM descuentos WHERE nombre = 'Pago al contado'").fetchone() == (None,)


# --- Enlaces -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tipo", "con_convocatoria", "rechazado"),
    [
        ("formulario_inscripcion", True, True),  # nunca un formulario propio de una versión
        ("normas_posgrado", True, True),
        ("grupo_estudiantes", False, True),  # el grupo siempre es de una versión
        ("grupo_estudiantes", True, False),
        ("grupo_docentes", True, True),  # tipo retirado
    ],
)
def test_alcance_de_cada_tipo_de_enlace(bd, tipo, con_convocatoria, rechazado):
    convocatoria = bd.execute("SELECT id FROM convocatorias LIMIT 1").fetchone()[0] if con_convocatoria else None
    # Migración 29: el grupo debe ser una invitación de WhatsApp; aquí se prueba solo el
    # alcance, así que el grupo usa una invitación con forma válida.
    url = "https://chat.whatsapp.com/PruebaAlcance13" if tipo == "grupo_estudiantes" else "https://ejemplo.test"
    assert rechaza(bd, "INSERT INTO enlaces (convocatoria_id, tipo, url) VALUES (%s, %s, %s)",
                   (convocatoria, tipo, url)) == rechazado


def test_el_formulario_institucional_es_el_unico(bd):
    urls = bd.execute("SELECT url FROM enlaces WHERE tipo = 'formulario_inscripcion'").fetchall()
    assert urls == [("https://posgrado-form.inteligencianegociosucb.cloud/",)]


# --- Requisitos y pasos --------------------------------------------------------------------


def test_requisitos_institucionales_con_dos_indispensables(bd):
    filas = bd.execute("SELECT documento FROM requisitos_inscripcion WHERE indispensable ORDER BY id").fetchall()
    assert [f[0] for f in filas] == ["Diploma Académico o Título en Provisión Nacional", "Documento de identidad"]


def test_un_requisito_indispensable_no_tiene_plazo(bd):
    insertar = "INSERT INTO requisitos_inscripcion (documento, indispensable, plazo_entrega) VALUES (%s, %s, %s)"
    assert rechaza(bd, insertar, ("Carta", True, "Hasta el primer día de clases"))
    assert not rechaza(bd, insertar, ("Carta", False, "Hasta el primer día de clases"))


def test_pasos_de_inscripcion_institucionales(bd):
    filas = bd.execute("SELECT orden FROM pasos_inscripcion ORDER BY orden").fetchall()
    assert [f[0] for f in filas] == [3, 5, 6]


@pytest.mark.parametrize(
    ("tabla", "marcador", "rechazado"),
    [
        ("pasos_inscripcion", "{coordinador}", False),
        ("pasos_inscripcion", "{agenda}", True),  # la agenda ya no es un dato de la carrera
        ("pasos_inscripcion", "{responsable}", True),
        ("pasos_titulacion_diplomado", "{responsable}", False),
        ("pasos_titulacion_diplomado", "{formulario}", True),
    ],
)
def test_marcadores_admitidos(bd, tabla, marcador, rechazado):
    if tabla == "pasos_inscripcion":
        consulta, parametros = "INSERT INTO pasos_inscripcion (orden, instruccion) VALUES (9, %s)", ()
    else:
        carrera = bd.execute("SELECT id FROM carreras LIMIT 1").fetchone()[0]
        consulta = "INSERT INTO pasos_titulacion_diplomado (carrera_id, orden, instruccion) VALUES (%s, 9, %s)"
        parametros = (carrera,)
    assert rechaza(bd, consulta, (*parametros, f"Escribe a {marcador}.")) == rechazado


def test_titulacion_via_diplomado_de_sistemas(bd):
    filas = bd.execute(
        "SELECT pt.orden, pt.instruccion FROM pasos_titulacion_diplomado pt "
        "JOIN carreras ca ON ca.id = pt.carrera_id WHERE ca.nombre = 'Ingeniería de Sistemas' ORDER BY pt.orden"
    ).fetchall()
    assert [f[0] for f in filas] == [1, 2, 4]
    assert "{responsable}" in filas[0][1]
    assert "https://calendar.app.google/" in filas[1][1]  # la agenda quedó en el texto


# --- Contactos y versiones -------------------------------------------------------------------


def test_telefono_del_coordinador_con_formato_internacional(bd):
    # Migración 23: el teléfono es del usuario, no del departamento.
    actualizar = ("UPDATE usuarios SET telefono_publico = %s "
                  "WHERE id = (SELECT coordinador_id FROM departamentos LIMIT 1)")
    assert rechaza(bd, actualizar, ("70000000",))
    assert not rechaza(bd, actualizar, ("+59170000000",))


def test_las_cuatro_versiones_tienen_objetivo_y_perfil_de_egreso(bd):
    faltan = bd.execute(
        "SELECT count(*) FROM convocatorias WHERE objetivo IS NULL OR perfil_egreso IS NULL"
    ).fetchone()[0]
    assert faltan == 0


def test_plantel_en_el_orden_de_los_modulos(bd):
    sin_docente = bd.execute(
        "SELECT p.nombre, m.orden FROM contenidos_academicos m JOIN convocatorias c ON c.id = m.convocatoria_id "
        "JOIN programas p ON p.id = c.programa_id "
        "WHERE NOT EXISTS (SELECT 1 FROM contenidos_docentes md WHERE md.contenido_id = m.id)"
    ).fetchall()
    # Solo el taller de la monografía de Ciencia de Datos queda sin docente.
    assert sin_docente == [("Diplomado en Ciencia de Datos y Machine Learning", 7)]


def test_ya_no_existen_fuentes_ni_tablas_de_perfiles(bd):
    for tabla in ("fuentes", "pasos_perfiles", "requisitos_perfiles"):
        assert bd.execute("SELECT to_regclass(%s)", (tabla,)).fetchone()[0] is None
