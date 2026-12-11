"""Programas y convocatorias contra PostgreSQL real, con los privilegios de la aplicación.

Base propia migrada desde cero (con los datos de la V5), porque aquí se confirman
transacciones. Comprueba también lo que ve el chat: un borrador no se ofrece y una
convocatoria publicada desde el panel sí.
"""

from contextlib import contextmanager
from dataclasses import replace
from datetime import date

import pytest

from app.adaptadores.salida.postgres.acceso import UnidadDeTrabajoAccesoPostgres
from app.adaptadores.salida.postgres.convocatorias import UnidadDeTrabajoConvocatoriasPostgres
from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from app.aplicacion.panel.convocatorias import ServiciosConvocatorias, ServiciosProgramas
from app.dominio.convocatorias import DatosPrograma
from app.dominio.errores import ConflictoDeRevision, ReglaIncumplida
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

        def usuario(self, usuario_id):
            """Como lo carga el panel en cada solicitud: con su alcance actual."""
            with UnidadDeTrabajoAccesoPostgres(como_aplicacion) as unidad:
                return unidad.cuentas.cargar_usuario(usuario_id)

    s = Sistema()
    nueva_unidad = lambda: UnidadDeTrabajoConvocatoriasPostgres(como_aplicacion)  # noqa: E731
    s.convocatorias, s.programas = ServiciosConvocatorias(nueva_unidad), ServiciosProgramas(nueva_unidad)
    s.oferta = OfertaPostgres(como_aplicacion)
    s.como_aplicacion = como_aplicacion
    [(s.coordinador_id,)] = s.consulta("SELECT coordinador_id FROM departamentos ORDER BY id LIMIT 1")
    [(s.v5, s.programa_id)] = s.consulta(
        "SELECT c.id, c.programa_id FROM convocatorias c JOIN programas p ON p.id = c.programa_id "
        "WHERE p.nombre LIKE %s AND c.numero_version = 5", ("Diplomado en Ciberseguridad%",))
    return s


def test_duplicar_la_v5_copia_modulos_docentes_y_plan(sistema):
    coordinador = sistema.usuario(sistema.coordinador_id)
    v6, numero = sistema.convocatorias.duplicar(coordinador, sistema.v5)
    assert numero == 6
    cuenta = lambda sql, cid: sistema.consulta(sql, (cid,))[0][0]  # noqa: E731
    for sql in ("SELECT count(*) FROM contenidos_academicos WHERE convocatoria_id = %s",
                "SELECT count(*) FROM contenidos_docentes cd JOIN contenidos_academicos c ON c.id = cd.contenido_id "
                "WHERE c.convocatoria_id = %s",
                "SELECT count(*) FROM planes_pago WHERE convocatoria_id = %s"):
        assert cuenta(sql, v6) == cuenta(sql, sistema.v5) > 0
    ficha = sistema.convocatorias.ficha(coordinador, v6)
    assert (ficha.convocatoria.estado, ficha.convocatoria.datos.fecha_inicio) == ("borrador", None)
    assert ficha.convocatoria.datos.objetivo == sistema.convocatorias.ficha(coordinador, sistema.v5).convocatoria.datos.objetivo
    sistema.v6 = v6


def test_el_borrador_no_se_ofrece_en_el_chat_y_publicado_si(sistema):
    coordinador = sistema.usuario(sistema.coordinador_id)
    assert sistema.v6 not in [c.id for c in sistema.oferta.listar_vigentes()]
    ficha = sistema.convocatorias.ficha(coordinador, sistema.v6)
    datos = replace(ficha.convocatoria.datos, fecha_inicio=date(2027, 7, 5), fecha_fin=date(2027, 12, 20))
    sistema.convocatorias.editar(coordinador, sistema.v6, ficha.convocatoria.revision, datos)
    revision = sistema.convocatorias.ficha(coordinador, sistema.v6).convocatoria.revision
    sistema.convocatorias.cambiar_estado(coordinador, sistema.v6, revision, "inscripciones_abiertas")
    vigentes = {c.id: c for c in sistema.oferta.listar_vigentes()}
    assert vigentes[sistema.v6].numero_version == 6
    assert sistema.oferta.buscar_ficha(sistema.v6).fecha_inicio == date(2027, 7, 5)


def test_la_revision_de_la_base_detecta_la_edicion_simultanea(sistema):
    coordinador = sistema.usuario(sistema.coordinador_id)
    ficha = sistema.convocatorias.ficha(coordinador, sistema.v6).convocatoria
    sistema.convocatorias.editar(coordinador, sistema.v6, ficha.revision, replace(ficha.datos, horario="Sábados"))
    with pytest.raises(ConflictoDeRevision):
        sistema.convocatorias.editar(coordinador, sistema.v6, ficha.revision, replace(ficha.datos, horario="Domingos"))
    assert sistema.consulta("SELECT horario_general FROM convocatorias WHERE id = %s", (sistema.v6,)) == [("Sábados",)]


def test_un_borrador_se_elimina_con_todo_y_una_publicada_no(sistema):
    coordinador = sistema.usuario(sistema.coordinador_id)
    v7, _ = sistema.convocatorias.duplicar(coordinador, sistema.v5)
    sistema.convocatorias.eliminar(coordinador, v7)
    assert sistema.consulta("SELECT count(*) FROM contenidos_academicos WHERE convocatoria_id = %s", (v7,)) == [(0,)]
    with pytest.raises(ReglaIncumplida, match="cancela"):
        sistema.convocatorias.eliminar(coordinador, sistema.v6)


def test_el_disparador_impide_borrar_una_publicada_aunque_se_salte_la_regla(sistema):
    with pytest.raises(ReglaIncumplida), UnidadDeTrabajoConvocatoriasPostgres(sistema.como_aplicacion) as unidad:
        unidad.convocatorias.eliminar(sistema.v6)
        unidad.confirmar()


def test_registrar_un_programa_lo_deja_en_el_alcance(sistema):
    coordinador = sistema.usuario(sistema.coordinador_id)
    _, lugares = sistema.programas.opciones(coordinador)
    departamento = next(l for l in lugares if l.carrera_id is None)
    programa_id = sistema.programas.registrar(
        coordinador, DatosPrograma("Maestría de Prueba en Ingeniería", 3, None), departamento.departamento_id)
    assert programa_id in sistema.usuario(sistema.coordinador_id).programas
    with pytest.raises(ReglaIncumplida, match="Ya existe"):
        sistema.programas.registrar(coordinador, DatosPrograma("maestría de prueba en ingeniería", 3, None),
                                    departamento.departamento_id)


def test_asignar_un_programa_a_un_responsable(sistema):
    coordinador = sistema.usuario(sistema.coordinador_id)
    lista, responsables = sistema.programas.responsables(coordinador)
    responsable = responsables[0]
    ajeno = next(f.programa.id for f in lista if f.responsable_de_carrera != responsable.nombre)
    sistema.programas.asignar(coordinador, ajeno, responsable.id)
    sistema.programas.asignar(coordinador, ajeno, responsable.id)  # dos veces: una sola asignación
    assert ajeno in sistema.usuario(responsable.id).programas
    sistema.programas.quitar(coordinador, ajeno, responsable.id)
    assert ajeno not in sistema.usuario(responsable.id).programas
