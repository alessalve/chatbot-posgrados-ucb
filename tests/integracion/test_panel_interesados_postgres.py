"""Interesados y planillas (etapa 7) contra PostgreSQL real, con los privilegios de la aplicación.

Base propia migrada desde cero. Personas ficticias (celulares +5917000009x). Comprueba
lo que las pruebas en memoria no pueden:

- que la vista reporte_seguimiento (migración 30) entrega lo que el panel necesita;
- que la revisión la sube la base (disparador) y una edición con revisión vieja no pisa nada;
- el ciclo de una inscripción: confirmar, retirar y volver a confirmar, con su historial;
- descargar la planilla, editar 3 filas y subirla → 3 cambios; planilla vieja → 1 conflicto;
- que el responsable académico, desde la migración 30, puede editar e importar, pero
  solo sobre los programas de su carrera.
"""

from contextlib import contextmanager
from datetime import date
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.adaptadores.salida.archivos.disco import AlmacenEnDisco
from app.adaptadores.salida.excel.planillas import PlanillasExcel
from app.adaptadores.salida.postgres.acceso import UnidadDeTrabajoAccesoPostgres
from app.adaptadores.salida.postgres.seguimiento import UnidadDeTrabajoInteresadosPostgres
from app.adaptadores.salida.reloj import RelojDelSistema
from app.aplicacion.panel.interesados import ServiciosInteresados
from app.aplicacion.panel.planillas import ServiciosPlanillas
from app.aplicacion.panel.puertos import FiltroSeguimiento
from app.dominio.errores import ConflictoDeRevision, NoEncontrado, ReglaIncumplida
from app.dominio.interesados import DatosPersona, DatosSeguimiento
from scripts.migrar import conectar, leer_secuencia, migrar
from tests.integracion.conftest import rechaza
from tests.test_panel_planillas import Libro


@pytest.fixture(scope="module")
def sistema(crear_base, tmp_path_factory):
    config, crear = crear_base
    nombre = crear()
    with conectar(config, nombre) as conexion:
        migrar(conexion, leer_secuencia(), salida=lambda _: None)
        # Un responsable académico de Ingeniería Industrial (carrera 2): no ve Ciberseguridad.
        [(responsable_id,)] = conexion.execute(
            "INSERT INTO usuarios (nombre, correo, rol_id) "
            "SELECT 'Responsable Prueba', 'responsable.prueba@ucb.edu.bo', id FROM roles "
            "WHERE codigo = 'responsable_academico' RETURNING id").fetchall()
        conexion.execute("UPDATE carreras SET responsable_academico_id = %s WHERE id = 2", (responsable_id,))
        conexion.commit()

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
            with UnidadDeTrabajoAccesoPostgres(como_aplicacion) as unidad:
                return unidad.cuentas.cargar_usuario(usuario_id)

        def coordinador(self):
            return self.usuario(self.coordinador_id)

        def filas(self, persona_id):
            return self.interesados.ficha(self.coordinador(), persona_id).filas

    s = Sistema()
    reloj = RelojDelSistema()
    unidad = lambda: UnidadDeTrabajoInteresadosPostgres(como_aplicacion)  # noqa: E731
    s.interesados = ServiciosInteresados(unidad, reloj)
    s.almacen = AlmacenEnDisco(tmp_path_factory.mktemp("almacen"))
    s.planillas = ServiciosPlanillas(unidad, PlanillasExcel(), s.almacen, reloj)
    s.como_aplicacion = como_aplicacion
    s.responsable_id = responsable_id
    [(s.coordinador_id,)] = s.consulta("SELECT coordinador_id FROM departamentos ORDER BY id LIMIT 1")
    [(s.v5,)] = s.consulta(
        "SELECT c.id FROM convocatorias c JOIN programas p ON p.id = c.programa_id "
        "WHERE p.nombre LIKE %s AND c.numero_version = 5", ("Diplomado en Ciberseguridad%",))
    coordinador = s.coordinador()
    s.personas = {
        nombre: s.interesados.registrar(coordinador, DatosPersona(nombre, celular), s.v5, DatosSeguimiento())
        for nombre, celular in (("Luis", "70000091"), ("Eva", "70000092"), ("Juan", "70000093"))
    }
    return s


def test_registrar_deja_el_origen_y_el_consentimiento_de_seguimiento(sistema):
    luis = sistema.personas["Luis"]
    assert sistema.consulta("SELECT canal_origen, telefono FROM interesados WHERE id = %s", (luis,)) == [
        ("panel", "+59170000091")]
    assert sistema.consulta("SELECT finalidad, origen FROM consentimientos_contacto WHERE interesado_id = %s",
                            (luis,)) == [("seguimiento", "panel")]
    [fila] = sistema.filas(luis)
    assert (fila.convocatoria_id, fila.estado_interes, fila.estado_inscripcion) == (sistema.v5, "nuevo",
                                                                                  "sin_confirmar")
    assert fila.interes_id and fila.revision_interes == 1


def test_la_revision_la_sube_la_base_y_una_vieja_no_pisa(sistema):
    eva = sistema.personas["Eva"]
    coordinador = sistema.coordinador()
    revision = sistema.interesados.ficha(coordinador, eva).persona.revision
    sistema.interesados.editar_persona(coordinador, eva, revision, DatosPersona("Eva", "70000092", "Rojas"))
    assert sistema.interesados.ficha(coordinador, eva).persona.revision == revision + 1
    with pytest.raises(ConflictoDeRevision):
        sistema.interesados.editar_persona(coordinador, eva, revision, DatosPersona("Eva", "70000092", "Vargas"))
    assert sistema.consulta("SELECT apellidos FROM interesados WHERE id = %s", (eva,)) == [("Rojas",)]


def test_el_celular_de_otra_persona_se_rechaza(sistema):
    with pytest.raises(ReglaIncumplida):
        sistema.interesados.editar_persona(sistema.coordinador(), sistema.personas["Juan"], 1,
                                           DatosPersona("Juan", "70000091"))


def test_confirmar_retirar_y_volver_a_confirmar(sistema):
    juan, coordinador = sistema.personas["Juan"], sistema.coordinador()
    [perfil] = sistema.consulta("SELECT id FROM perfiles_postulante WHERE activo ORDER BY orden LIMIT 1")
    sistema.interesados.confirmar_inscripcion(coordinador, juan, sistema.v5, perfil[0], date.today())
    [fila] = sistema.filas(juan)
    assert fila.estado_inscripcion == "confirmada" and fila.inscripcion_id
    with pytest.raises(ReglaIncumplida):
        sistema.interesados.confirmar_inscripcion(coordinador, juan, sistema.v5, perfil[0], None)
    sistema.interesados.retirar_inscripcion(coordinador, juan, sistema.v5)
    assert [f.estado_inscripcion for f in sistema.filas(juan)] == ["retirada"]
    sistema.interesados.confirmar_inscripcion(coordinador, juan, sistema.v5, perfil[0], None)
    assert sistema.consulta(
        "SELECT count(*), count(retirada_en) FROM inscripciones WHERE interesado_id = %s", (juan,)) == [(2, 1)]


def test_la_planilla_tres_cambios_y_luego_un_conflicto(sistema):
    coordinador = sistema.coordinador()
    contenido = sistema.planillas.descargar(coordinador, FiltroSeguimiento(convocatoria_id=sistema.v5))
    hoja = load_workbook(BytesIO(contenido)).sheetnames
    assert any(n.startswith("V5") for n in hoja)
    libro = Libro(contenido)
    libro.poner("V5", "Luis", "Correo", "luis@ejemplo.com")
    libro.poner("V5", "Eva", "Estado del interés", "Contactado")
    libro.poner("V5", "Juan", "Notas", "Pidió el plan de pagos")
    previa = sistema.planillas.vista_previa(coordinador, libro.bytes())
    assert sorted(f.estado for f in previa.filas if f.estado != "sin_cambios") == ["cambiara"] * 3
    assert sistema.planillas.confirmar(coordinador, previa.ruta).aplicables == 3
    assert sistema.consulta("SELECT correo FROM interesados WHERE id = %s", (sistema.personas["Luis"],)) == [
        ("luis@ejemplo.com",)]
    assert [f.estado_interes for f in sistema.filas(sistema.personas["Eva"])] == ["contactado"]
    # La misma planilla (ya vieja) con otro cambio de Eva: su interés cambió después → conflicto.
    libro.poner("V5", "Eva", "Notas", "Otra nota")
    otra = sistema.planillas.vista_previa(coordinador, libro.bytes())
    eva = next(f for f in otra.filas if f.persona.startswith("Eva"))
    assert eva.estado == "conflicto"
    sistema.planillas.descartar(coordinador, otra.ruta)
    assert [f.notas for f in sistema.filas(sistema.personas["Eva"])] == [None]


def test_una_fila_nueva_de_la_planilla_queda_con_origen_planilla(sistema):
    coordinador = sistema.coordinador()
    libro = Libro(sistema.planillas.descargar(coordinador, FiltroSeguimiento(convocatoria_id=sistema.v5)))
    libro.agregar("V5", {"Nombres": "Carla", "Celular": "70000094"})
    previa = sistema.planillas.vista_previa(coordinador, libro.bytes())
    sistema.planillas.confirmar(coordinador, previa.ruta)
    assert sistema.consulta(
        "SELECT i.canal_origen, c.origen FROM interesados i JOIN consentimientos_contacto c ON c.interesado_id = i.id "
        "WHERE i.telefono = '+59170000094'") == [("planilla", "planilla")]


def test_el_responsable_puede_editar_pero_solo_su_alcance(sistema):
    responsable = sistema.usuario(sistema.responsable_id)
    assert {"editar_interesados", "importar_planillas", "enviar_invitaciones"} <= responsable.permisos
    with pytest.raises(NoEncontrado):  # Ciberseguridad es de Ingeniería de Sistemas
        sistema.interesados.ficha(responsable, sistema.personas["Luis"])
    assert sistema.interesados.listar(responsable, FiltroSeguimiento()).filas == []


def test_la_base_rechaza_dos_inscripciones_vigentes(sistema):
    with sistema.como_aplicacion() as bd:
        assert rechaza(bd, """
            INSERT INTO inscripciones (interesado_id, convocatoria_id, perfil_id, confirmado_por)
            SELECT %s, %s, perfil_id, confirmado_por FROM inscripciones
            WHERE interesado_id = %s AND retirada_en IS NULL
            """, (sistema.personas["Juan"], sistema.v5, sistema.personas["Juan"]))
