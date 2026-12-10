"""Migraciones 17 a 20 (decisiones del 09/12/2026), tras revisar cómo encajaría un
doctorado o una maestría en el modelo:

- 17: requisitos de inscripción por tipo de programa;
- 18: los módulos pasan a ser el contenido académico, con un tipo de un catálogo;
- 19: la duración se guarda tal como se publica;
- 20: la base ya no calcula el precio al contado; los descuentos se informan tal cual.

Los programas de prueba se crean dentro de la transacción de cada prueba y se revierten:
el doctorado y la maestría no son del departamento del proyecto y no se cargan.
"""

from contextlib import nullcontext

from app.adaptadores.salida.postgres.inscripcion import InscripcionPostgres
from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from tests.integracion.conftest import rechaza

CIBERSEGURIDAD = "Diplomado en Ciberseguridad de Desarrollo y Operaciones"
ROBOTICA = "Diplomado en Automatización y Robótica Industrial"


def _convocatoria(bd, programa):
    return bd.execute(
        "SELECT c.id FROM convocatorias c JOIN programas p ON p.id = c.programa_id WHERE p.nombre = %s",
        (programa,),
    ).fetchone()[0]


def _programa_de_prueba(bd, tipo, carrera=None):
    """Una versión nueva de un programa del tipo dado, en el departamento existente."""
    programa = bd.execute(
        "INSERT INTO programas (nombre, tipo_programa_id, departamento_id, carrera_id) "
        "SELECT %s, (SELECT id FROM tipos_programa WHERE codigo = %s), d.id, "
        "(SELECT id FROM carreras WHERE nombre = %s) "
        "FROM departamentos d ORDER BY d.id LIMIT 1 RETURNING id",
        (f"Programa de prueba ({tipo})", tipo, carrera),
    ).fetchone()[0]
    return bd.execute(
        "INSERT INTO convocatorias (programa_id, numero_version, sede) VALUES (%s, 1, 'Cochabamba') RETURNING id",
        (programa,)
    ).fetchone()[0]


def _inscripcion(bd):
    return InscripcionPostgres(lambda: nullcontext(bd))


# --- 17: requisitos por tipo de programa -----------------------------------------------------


def test_un_tipo_con_requisitos_propios_usa_solo_esos(bd):
    doctorado = _programa_de_prueba(bd, "doctorado")
    bd.execute(
        "INSERT INTO requisitos_inscripcion (documento, tipo_programa_id, indispensable) "
        "SELECT documento, (SELECT id FROM tipos_programa WHERE codigo = 'doctorado'), true "
        "FROM (VALUES (1, 'Plan de investigación'), (2, 'Diploma académico de maestría')) v (n, documento) "
        "ORDER BY n"
    )
    documentos = [r.documento for r in _inscripcion(bd).buscar_inscripcion(doctorado).requisitos]
    assert documentos == ["Plan de investigación", "Diploma académico de maestría"]


def test_sin_requisitos_propios_rigen_los_generales(bd):
    maestria = _programa_de_prueba(bd, "maestria")
    generales = [r.documento for r in _inscripcion(bd).buscar_inscripcion(_convocatoria(bd, CIBERSEGURIDAD)).requisitos]
    assert [r.documento for r in _inscripcion(bd).buscar_inscripcion(maestria).requisitos] == generales
    assert "Documento de identidad" in generales


def test_el_tipo_del_requisito_debe_existir(bd):
    assert rechaza(bd, "INSERT INTO requisitos_inscripcion (documento, tipo_programa_id) VALUES ('X', 999)")


# --- Perfil de titulación vía diplomado --------------------------------------------------------


def test_titulacion_via_diplomado_solo_donde_hay_pasos(bd):
    inscripcion = _inscripcion(bd)

    def codigos(convocatoria):
        return [p.codigo for p in inscripcion.listar_perfiles(convocatoria)]

    # Ingeniería de Sistemas tiene los pasos: la V5 de Ciberseguridad lo ofrece.
    assert "titulacion_diplomado" in codigos(_convocatoria(bd, CIBERSEGURIDAD))
    # Mecatrónica no los tiene cargados.
    assert "titulacion_diplomado" not in codigos(_convocatoria(bd, ROBOTICA))
    # Una maestría nunca, aunque sea de una carrera con pasos.
    assert "titulacion_diplomado" not in codigos(_programa_de_prueba(bd, "maestria", "Ingeniería de Sistemas"))
    # La ficha de inscripción usa la misma lista que el menú.
    robotica = _convocatoria(bd, ROBOTICA)
    assert inscripcion.buscar_inscripcion(robotica).perfiles == inscripcion.listar_perfiles(robotica)


# --- 18: contenido académico ---------------------------------------------------------------


def test_los_modulos_ahora_son_contenido_academico(bd):
    assert bd.execute("SELECT to_regclass('modulos'), to_regclass('modulos_docentes')").fetchone() == (None, None)
    total = bd.execute("SELECT count(*) FROM contenidos_academicos").fetchone()[0]
    con_docente = bd.execute("SELECT count(*) FROM contenidos_docentes").fetchone()[0]
    assert total > 0 and con_docente > 0  # los datos y sus docentes se conservaron


def test_el_tipo_de_contenido_sale_del_catalogo(bd):
    maestria = _programa_de_prueba(bd, "maestria")
    insertar = ("INSERT INTO contenidos_academicos (convocatoria_id, orden, nombre, tipo_contenido_id) "
                "VALUES (%s, %s, %s, (SELECT id FROM tipos_contenido_academico WHERE codigo = %s))")
    assert not rechaza(bd, insertar, (maestria, 1, "Diplomado en Docencia en Educación Superior", "diplomado"))
    assert rechaza(bd, insertar, (maestria, 2, "Seminario", "seminario"))  # no está en el catálogo
    # Agregar un tipo al catálogo basta para usarlo, sin cambiar el esquema.
    bd.execute("INSERT INTO tipos_contenido_academico (codigo, nombre) VALUES ('seminario', 'Seminario')")
    assert not rechaza(bd, insertar, (maestria, 2, "Seminario", "seminario"))


def test_la_aplicacion_solo_lee_el_catalogo_de_contenidos(bd):
    puede = bd.execute(
        "SELECT has_table_privilege('chatbot_aplicacion', 'tipos_contenido_academico', 'SELECT'), "
        "has_table_privilege('chatbot_aplicacion', 'tipos_contenido_academico', 'INSERT')"
    ).fetchone()
    assert puede == (True, False)


# --- 19: duración literal -----------------------------------------------------------------


def test_la_duracion_paso_a_texto(bd):
    oferta = OfertaPostgres(lambda: nullcontext(bd))
    assert oferta.buscar_ficha(_convocatoria(bd, CIBERSEGURIDAD)).duracion == "6 meses"
    doctorado = _programa_de_prueba(bd, "doctorado")
    bd.execute("UPDATE convocatorias SET duracion = '8 semestres' WHERE id = %s", (doctorado,))
    assert oferta.buscar_ficha(doctorado).duracion == "8 semestres"
    assert rechaza(bd, "UPDATE convocatorias SET duracion = '  ' WHERE id = %s", (doctorado,))


# --- 20: sin precio calculado -------------------------------------------------------------


def test_ya_no_hay_plan_al_contado_calculado(bd):
    assert bd.execute("SELECT to_regclass('planes_ofrecidos')").fetchone()[0] is None
    ficha = OfertaPostgres(lambda: nullcontext(bd)).buscar_ficha(_convocatoria(bd, CIBERSEGURIDAD))
    assert [p.nombre for p in ficha.planes] == ["Regular"]  # el plan publicado, sin otro calculado
    contado = [d for d in ficha.descuentos if d.para_todos]
    assert [(d.nombre, str(d.porcentaje)) for d in contado] == [("Pago al contado", "8.00")]


def test_un_programa_sin_precio_ni_datos_se_registra(bd):
    # Lo mínimo que exige la base: nombre, tipo, departamento, número de versión y sede.
    convocatoria = _programa_de_prueba(bd, "maestria")
    ficha = OfertaPostgres(lambda: nullcontext(bd)).buscar_ficha(convocatoria)
    assert (ficha.planes, ficha.modulos, ficha.duracion, ficha.modalidad) == ([], [], None, None)
