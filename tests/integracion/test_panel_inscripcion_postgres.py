"""Pasos, requisitos, titulación, perfiles y contactos contra PostgreSQL real, con los
privilegios de la aplicación.

Base propia migrada desde cero (con los datos reales de la V5). Comprueba lo que las
pruebas en memoria no pueden: que la base rechaza un marcador desconocido aunque se salte
el dominio, que la migración 28 permite registrar contactos y que el chat publica lo que
el panel cambia.
"""

from contextlib import contextmanager

import pytest

from app.adaptadores.salida.postgres.acceso import UnidadDeTrabajoAccesoPostgres
from app.adaptadores.salida.postgres.inscripcion import InscripcionPostgres
from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from app.adaptadores.salida.postgres.procedimientos import UnidadDeTrabajoInscripcionPostgres
from app.aplicacion.panel.inscripcion import (
    ServiciosContactos,
    ServiciosInscripcion,
    ServiciosPerfiles,
    ServiciosTitulacion,
)
from app.dominio.errores import ReglaIncumplida
from app.dominio.procedimientos import DatosContacto, DatosPaso, DatosPerfil, DatosRequisito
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

        def inscripcion_v5(self):
            return self.chat.buscar_inscripcion(self.v5)

    s = Sistema()
    nueva_unidad = lambda: UnidadDeTrabajoInscripcionPostgres(como_aplicacion)  # noqa: E731
    s.inscripcion, s.titulacion = ServiciosInscripcion(nueva_unidad), ServiciosTitulacion(nueva_unidad)
    s.perfiles, s.contactos = ServiciosPerfiles(nueva_unidad), ServiciosContactos(nueva_unidad)
    s.chat, s.oferta, s.como_aplicacion = InscripcionPostgres(como_aplicacion), OfertaPostgres(como_aplicacion), \
        como_aplicacion
    [(s.coordinador_id,)] = s.consulta("SELECT coordinador_id FROM departamentos ORDER BY id LIMIT 1")
    [(s.v5,)] = s.consulta(
        "SELECT c.id FROM convocatorias c JOIN programas p ON p.id = c.programa_id "
        "WHERE p.nombre LIKE %s AND c.numero_version = 5", ("Diplomado en Ciberseguridad%",))
    [(s.diplomado,)] = s.consulta("SELECT id FROM tipos_programa WHERE codigo = 'diplomado'")
    [(s.sistemas,)] = s.consulta("SELECT id FROM carreras WHERE nombre = 'Ingeniería de Sistemas'")
    return s


def test_los_datos_cargados_se_ven_como_en_el_chat(sistema):
    pagina = sistema.inscripcion.pagina(sistema.coordinador(), None)
    assert [p.datos.orden for p in pagina.pasos] == [p.orden for p in sistema.inscripcion_v5().pasos]
    recorrido = sistema.titulacion.pagina(sistema.coordinador(), sistema.sistemas).recorrido
    assert [(r.origen, r.paso.datos.orden) for r in recorrido] == [
        ("titulación", 1), ("titulación", 2), ("inscripción", 3), ("titulación", 4), ("inscripción", 5),
        ("inscripción", 6)]


def test_un_paso_propio_del_diplomado_reemplaza_a_los_generales_en_el_chat(sistema):
    coordinador = sistema.coordinador()
    nuevo = sistema.inscripcion.agregar_paso(coordinador, sistema.diplomado,
                                             DatosPaso(3, "Completa el formulario de diplomados: {formulario}"))
    assert [p.instruccion for p in sistema.inscripcion_v5().pasos] == [
        "Completa el formulario de diplomados: {formulario}"]
    sistema.inscripcion.eliminar_paso(coordinador, nuevo)
    assert [p.orden for p in sistema.inscripcion_v5().pasos] == [3, 5, 6]  # vuelven los generales


def test_la_base_rechaza_un_marcador_desconocido_aunque_se_salte_el_dominio(sistema):
    with pytest.raises(ReglaIncumplida), UnidadDeTrabajoInscripcionPostgres(sistema.como_aplicacion) as unidad:
        unidad.pasos_inscripcion.crear(None, DatosPaso(9, "Agenda: {agenda}"))  # sin validados()
        unidad.confirmar()
    with pytest.raises(ReglaIncumplida), UnidadDeTrabajoInscripcionPostgres(sistema.como_aplicacion) as unidad:
        unidad.pasos_inscripcion.crear(None, DatosPaso(3, "Repite el número 3."))  # orden único
        unidad.confirmar()


def test_un_requisito_nuevo_llega_al_chat(sistema):
    coordinador = sistema.coordinador()
    nuevo = sistema.inscripcion.agregar_requisito(coordinador, None, DatosRequisito(
        "Carta de motivos", "Una página", "hasta el inicio de clases", False))
    [carta] = [r for r in sistema.inscripcion_v5().requisitos if r.documento == "Carta de motivos"]
    assert (carta.indispensable, carta.plazo_entrega) == (False, "hasta el inicio de clases")
    with pytest.raises(ReglaIncumplida, match="ya está en la lista"):
        sistema.inscripcion.agregar_requisito(coordinador, None, DatosRequisito("carta de MOTIVOS"))
    sistema.inscripcion.eliminar_requisito(coordinador, nuevo)
    assert "Carta de motivos" not in [r.documento for r in sistema.inscripcion_v5().requisitos]


def test_un_paso_de_titulacion_editado_llega_al_chat(sistema):
    coordinador = sistema.coordinador()
    [primero, *_] = sistema.titulacion.pagina(coordinador, sistema.sistemas).pasos
    original = primero.datos
    sistema.titulacion.editar(coordinador, primero.id, DatosPaso(1, "Verifica con {responsable} tu Taller de Grado 2."))
    assert sistema.inscripcion_v5().pasos_titulacion[0].instruccion == "Verifica con {responsable} tu Taller de Grado 2."
    sistema.titulacion.editar(coordinador, primero.id, original)


def test_perfiles_nuevo_movido_y_desactivado_en_el_chat(sistema):
    coordinador = sistema.coordinador()
    nuevo = sistema.perfiles.registrar(coordinador, DatosPerfil("Becario de posgrado", "Persona con beca."))
    assert [p.codigo for p in sistema.chat.listar_perfiles(sistema.v5)][-1] == "becario_de_posgrado"
    sistema.perfiles.mover(coordinador, nuevo, "subir")
    assert [p.codigo for p in sistema.chat.listar_perfiles(sistema.v5)][-2] == "becario_de_posgrado"
    sistema.perfiles.activar(coordinador, nuevo, False)
    assert "becario_de_posgrado" not in [p.codigo for p in sistema.chat.listar_perfiles(sistema.v5)]
    assert "becario_de_posgrado" not in sistema.chat.perfiles_activos()


def test_desactivar_un_perfil_oculta_su_descuento_y_activarlo_lo_devuelve(sistema):
    coordinador = sistema.coordinador()
    [alumni] = [p for p in sistema.perfiles.listar(coordinador) if p.codigo == "alumni"]
    sistema.perfiles.activar(coordinador, alumni.id, False)
    assert "alumni" not in [d.perfil for d in sistema.oferta.buscar_ficha(sistema.v5).descuentos]
    sistema.perfiles.activar(coordinador, alumni.id, True)
    assert "alumni" in [d.perfil for d in sistema.oferta.buscar_ficha(sistema.v5).descuentos]


def test_la_migracion_28_permite_registrar_y_corregir_contactos(sistema):
    coordinador = sistema.coordinador()
    antes = len(sistema.chat.buscar_titulacion().contactos)
    nuevo = sistema.contactos.registrar(coordinador, DatosContacto(1, "Contacto de Prueba", "Secretaría", None,
                                                                   "70000099"))
    [*_, ultimo] = sistema.chat.buscar_titulacion().contactos  # el chat los da en el orden en que se registraron
    assert (ultimo.nombre, ultimo.telefono) == ("Contacto de Prueba", "+59170000099")
    [(administrativo,)] = sistema.consulta("SELECT id FROM tipos_contacto WHERE codigo = 'administrativo'")
    sistema.contactos.editar(coordinador, nuevo, DatosContacto(administrativo, "Contacto de Prueba", None,
                                                               "contacto.prueba@ucb.edu.bo"))
    assert len(sistema.chat.buscar_titulacion().contactos) == antes  # ya no es de titulación
    sistema.contactos.eliminar(coordinador, nuevo)
    assert sistema.consulta("SELECT count(*) FROM contactos_institucionales WHERE id = %s", (nuevo,)) == [(0,)]
