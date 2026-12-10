"""Migración 16 (decisión del 09/12/2026): los módulos no tienen fechas propias y la
descripción es opcional; el RAG solo recibe los módulos que la tienen. Desde la
migración 18 la tabla se llama contenidos_academicos."""

from contextlib import nullcontext

from app.adaptadores.salida.postgres.academico import AcademicoPostgres
from tests.integracion.conftest import rechaza

SIG = "Diplomado en Sistemas Integrados de Gestión de Calidad, Seguridad y Medio Ambiente"
CIBERSEGURIDAD = "Diplomado en Ciberseguridad de Desarrollo y Operaciones"


def _convocatoria(bd, programa):
    return bd.execute(
        "SELECT c.id FROM convocatorias c JOIN programas p ON p.id = c.programa_id WHERE p.nombre = %s",
        (programa,),
    ).fetchone()[0]


def test_los_modulos_ya_no_tienen_fechas(bd):
    columnas = {
        fila[0]
        for fila in bd.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'contenidos_academicos'"
        ).fetchall()
    }
    assert columnas == {"id", "convocatoria_id", "orden", "nombre", "tipo_contenido_id", "descripcion"}


def test_la_descripcion_es_opcional_pero_no_vacia(bd):
    convocatoria = _convocatoria(bd, SIG)
    insertar = ("INSERT INTO contenidos_academicos (convocatoria_id, orden, nombre, tipo_contenido_id, descripcion) "
                "VALUES (%s, %s, 'Nuevo', (SELECT id FROM tipos_contenido_academico WHERE codigo = 'modulo'), %s)")
    assert not rechaza(bd, insertar, (convocatoria, 90, None))
    assert rechaza(bd, insertar, (convocatoria, 91, "   "))


def test_el_rag_solo_recibe_modulos_con_descripcion(bd):
    academico = AcademicoPostgres(lambda: nullcontext(bd))
    assert academico.listar_modulos(_convocatoria(bd, SIG)) == []  # sin descripciones cargadas
    modulos = academico.listar_modulos(_convocatoria(bd, CIBERSEGURIDAD))
    assert len(modulos) == 6
    assert all(m.descripcion for m in modulos)
