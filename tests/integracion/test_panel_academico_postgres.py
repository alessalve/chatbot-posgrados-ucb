"""Contenido académico y docentes contra PostgreSQL real, con los privilegios de la aplicación.

Base propia migrada desde cero (con los datos reales de la V5 de Ciberseguridad).
Comprueba lo que las pruebas en memoria no pueden: que reordenar y eliminar respetan
la restricción de orden único (que PostgreSQL revisa fila por fila), que la clave
foránea impide borrar un docente que dicta, y que el chat lee el texto nuevo.
"""

from contextlib import contextmanager

import pytest

from app.adaptadores.salida.postgres.academico import AcademicoPostgres
from app.adaptadores.salida.postgres.acceso import UnidadDeTrabajoAccesoPostgres
from app.adaptadores.salida.postgres.docencia import UnidadDeTrabajoAcademicoPostgres
from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from app.aplicacion.panel.academico import ServiciosAcademicos, ServiciosDocentes
from app.dominio.docencia import DatosDocente, DatosModulo
from app.dominio.errores import ReglaIncumplida
from scripts.migrar import conectar, leer_secuencia, migrar


@pytest.fixture(scope="module")
def sistema(crear_base):
    config, crear = crear_base
    nombre = crear()
    with conectar(config, nombre) as conexion:
        migrar(conexion, leer_secuencia(), salida=lambda _: None)

    @contextmanager
    def como_aplicacion():
        with conectar(config, nombre) as conexion:
            conexion.execute("SET ROLE chatbot_aplicacion")
            conexion.commit()
            yield conexion

    class Sistema:
        def consulta(self, sql, parametros=()):
            with como_aplicacion() as conexion:
                return conexion.execute(sql, parametros).fetchall()

        def coordinador(self):
            with UnidadDeTrabajoAccesoPostgres(como_aplicacion) as unidad:
                return unidad.cuentas.cargar_usuario(self.coordinador_id)

        def ordenes(self):
            """(orden, nombre) de los módulos de la V5, tal como están en la base."""
            return self.consulta("SELECT orden, nombre FROM contenidos_academicos WHERE convocatoria_id = %s "
                                 "ORDER BY orden", (self.v5,))

    s = Sistema()
    nueva_unidad = lambda: UnidadDeTrabajoAcademicoPostgres(como_aplicacion)  # noqa: E731
    s.academicos, s.docentes = ServiciosAcademicos(nueva_unidad), ServiciosDocentes(nueva_unidad)
    s.chat_academico, s.oferta = AcademicoPostgres(como_aplicacion), OfertaPostgres(como_aplicacion)
    s.como_aplicacion = como_aplicacion
    [(s.coordinador_id,)] = s.consulta("SELECT coordinador_id FROM departamentos ORDER BY id LIMIT 1")
    [(s.v5,)] = s.consulta(
        "SELECT c.id FROM convocatorias c JOIN programas p ON p.id = c.programa_id "
        "WHERE p.nombre LIKE %s AND c.numero_version = 5", ("Diplomado en Ciberseguridad%",))
    return s


def test_subir_y_bajar_respetan_el_orden_unico(sistema):
    antes = sistema.ordenes()
    ultimo = sistema.academicos.contenido(sistema.coordinador(), sistema.v5).modulos[-1]
    sistema.academicos.mover(sistema.coordinador(), ultimo.id, "subir")
    despues = sistema.ordenes()
    assert [n for _, n in despues] == [n for _, n in antes[:-2]] + [antes[-1][1], antes[-2][1]]
    assert [o for o, _ in despues] == list(range(1, len(antes) + 1))
    sistema.academicos.mover(sistema.coordinador(), ultimo.id, "bajar")
    assert sistema.ordenes() == antes


def test_agregar_y_eliminar_dejan_el_orden_sin_huecos(sistema):
    coordinador = sistema.coordinador()
    antes = sistema.ordenes()
    nuevo = sistema.academicos.agregar(coordinador, sistema.v5, DatosModulo("Módulo de prueba", 1, "Texto."))
    assert sistema.ordenes()[-1] == (len(antes) + 1, "Módulo de prueba")
    sistema.academicos.mover(coordinador, nuevo, "subir")
    sistema.academicos.mover(coordinador, nuevo, "subir")  # queda en medio
    sistema.academicos.eliminar(coordinador, nuevo)
    assert sistema.ordenes() == antes


def test_el_chat_lee_la_descripcion_nueva_y_los_docentes_nuevos(sistema):
    coordinador = sistema.coordinador()
    primero = sistema.academicos.contenido(coordinador, sistema.v5).modulos[0]
    docente = sistema.docentes.registrar(coordinador, DatosDocente("Ing. Docente de Prueba", None, "+59100000099"))
    sistema.academicos.editar(coordinador, primero.id, DatosModulo(
        primero.datos.nombre, primero.datos.tipo_id, "Descripción reescrita desde el panel.",
        (*primero.datos.docentes, docente)))
    # Lo que usa el RAG (los vectores se recalculan porque el texto cambió) …
    assert sistema.chat_academico.buscar_modulo(sistema.v5, 1).descripcion == "Descripción reescrita desde el panel."
    # … y lo que muestra la ficha del programa.
    assert "Ing. Docente de Prueba" in sistema.oferta.buscar_ficha(sistema.v5).modulos[0].docentes
    sistema.docente_de_prueba = docente


def test_la_busqueda_ignora_tildes_y_trata_los_comodines_como_texto(sistema):
    coordinador = sistema.coordinador()
    sistema.docentes.registrar(coordinador, DatosDocente("Dra. Rocío Gutiérrez Ñuflo"))
    assert [d.datos.nombre_completo for d in sistema.docentes.listar(coordinador, "ROCIO gutierrez nuf")] == [
        "Dra. Rocío Gutiérrez Ñuflo"]
    assert sistema.docentes.listar(coordinador, "%") == []
    with pytest.raises(ReglaIncumplida, match="Ya hay un docente"):
        sistema.docentes.registrar(coordinador, DatosDocente("dra. rocío gutiérrez ñuflo"))


def test_un_docente_que_dicta_no_se_borra_ni_saltandose_la_regla(sistema):
    with pytest.raises(ReglaIncumplida, match="Quítalo primero"):
        sistema.docentes.eliminar(sistema.coordinador(), sistema.docente_de_prueba)
    # La clave foránea es la última barrera aunque alguien llame directo al repositorio.
    with pytest.raises(ReglaIncumplida), UnidadDeTrabajoAcademicoPostgres(sistema.como_aplicacion) as unidad:
        unidad.docentes.eliminar(sistema.docente_de_prueba)
        unidad.confirmar()


def test_un_telefono_fuera_de_formato_lo_rechaza_tambien_la_base(sistema):
    with pytest.raises(ReglaIncumplida), UnidadDeTrabajoAcademicoPostgres(sistema.como_aplicacion) as unidad:
        unidad.docentes.crear(DatosDocente("Sin validar", None, "71234567"))  # sin pasar por el dominio
        unidad.confirmar()
