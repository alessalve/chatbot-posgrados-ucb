"""Archivos y enlaces (etapa 6) contra PostgreSQL real, con los privilegios de la aplicación.

Base propia migrada desde cero (con los datos reales de la V5) y un almacén en una
carpeta temporal. Comprueba lo que las pruebas en memoria no pueden:

- que el chat publica el brochure nuevo y deja de publicar el reemplazado;
- que el QR solo se descarga mientras su medio de pago está habilitado;
- que un enlace retirado deja de ofrecerse (el formulario de inscripción);
- que la plantilla ligada a un requisito llega al chat;
- las barreras de la migración 29, aunque se salte el dominio.
"""

from contextlib import contextmanager

import pytest

from app.adaptadores.salida.archivos.disco import AlmacenEnDisco
from app.adaptadores.salida.postgres.acceso import UnidadDeTrabajoAccesoPostgres
from app.adaptadores.salida.postgres.archivos import ArchivosPostgres, UnidadDeTrabajoArchivosPostgres
from app.adaptadores.salida.postgres.inscripcion import InscripcionPostgres
from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from app.adaptadores.salida.postgres.procedimientos import UnidadDeTrabajoInscripcionPostgres
from app.aplicacion.panel.archivos import ArchivoSubido, ServiciosArchivos, ServiciosQrPago
from app.aplicacion.panel.enlaces import ServiciosEnlaces
from app.aplicacion.panel.inscripcion import ServiciosInscripcion
from app.dominio.errores import ReglaIncumplida
from app.dominio.procedimientos import DatosRequisito
from scripts.migrar import conectar, leer_secuencia, migrar
from tests.integracion.conftest import rechaza

MAXIMO = 1024 * 1024
PDF = b"%PDF-1.7\n" + b"0" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 200
FORMULARIO = "https://forms.office.com/r/PruebaEtapa6"


@pytest.fixture(scope="module")
def sistema(crear_base, tmp_path_factory):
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

        def ficha(self):
            return self.oferta.buscar_ficha(self.v5)

        def inscripcion_v5(self):
            return self.chat_inscripcion.buscar_inscripcion(self.v5)

    s = Sistema()
    s.almacen = AlmacenEnDisco(tmp_path_factory.mktemp("almacen"))
    unidad = lambda: UnidadDeTrabajoArchivosPostgres(como_aplicacion)  # noqa: E731
    s.archivos = ServiciosArchivos(unidad, s.almacen, MAXIMO)
    s.qr = ServiciosQrPago(unidad, s.almacen, MAXIMO)
    s.enlaces = ServiciosEnlaces(unidad)
    s.inscripcion = ServiciosInscripcion(lambda: UnidadDeTrabajoInscripcionPostgres(como_aplicacion))
    s.oferta = OfertaPostgres(como_aplicacion, "/archivos")
    s.chat_inscripcion = InscripcionPostgres(como_aplicacion, "/archivos")
    s.descargas = ArchivosPostgres(como_aplicacion)
    s.como_aplicacion = como_aplicacion
    [(s.coordinador_id,)] = s.consulta("SELECT coordinador_id FROM departamentos ORDER BY id LIMIT 1")
    [(s.v5,)] = s.consulta(
        "SELECT c.id FROM convocatorias c JOIN programas p ON p.id = c.programa_id "
        "WHERE p.nombre LIKE %s AND c.numero_version = 5", ("Diplomado en Ciberseguridad%",))
    return s


def test_el_chat_publica_el_brochure_nuevo_y_no_el_reemplazado(sistema):
    coordinador = sistema.coordinador()
    assert sistema.ficha().materiales == []
    viejo = sistema.archivos.subir_a_convocatoria(coordinador, sistema.v5, "brochure",
                                                  ArchivoSubido("Brochure V5", "brochure.pdf", PDF))
    [material] = sistema.ficha().materiales
    assert (material.tipo, material.adjunto.titulo, material.adjunto.url) == ("brochure", "Brochure V5",
                                                                              f"/archivos/{viejo}")
    sistema.archivos.reemplazar(coordinador, viejo, ArchivoSubido("Brochure V5 actualizado", "b2.pdf", PDF + b"2"))
    [material] = sistema.ficha().materiales
    assert material.adjunto.titulo == "Brochure V5 actualizado"
    # El reemplazado queda retirado: la descarga pública ya no lo entrega, el nuevo sí.
    assert sistema.descargas.buscar_archivo(viejo) is None
    nombre, mime, ruta = sistema.descargas.buscar_archivo(int(material.adjunto.url.rsplit("/", 1)[1]))
    assert (nombre, mime) == ("b2.pdf", "application/pdf")
    assert sistema.almacen.leer(ruta) == PDF + b"2"


def test_la_base_rechaza_dos_brochures_vigentes_aunque_se_salte_el_dominio(sistema):
    with sistema.como_aplicacion() as bd:
        assert rechaza(bd, """
            INSERT INTO archivos (convocatoria_id, tipo, titulo, nombre_archivo, tipo_mime, tamano_bytes,
                                  hash_sha256, ruta_almacenamiento)
            SELECT %s, 'brochure', 'Otro', 'otro.pdf', 'application/pdf', 10, repeat('a', 64), 'x/otro.pdf'
            """, (sistema.v5,))


def test_la_base_rechaza_un_formato_que_no_corresponde_al_tipo(sistema):
    with sistema.como_aplicacion() as bd:
        assert rechaza(bd, """
            INSERT INTO archivos (tipo, titulo, nombre_archivo, tipo_mime, tamano_bytes, hash_sha256,
                                  ruta_almacenamiento)
            VALUES ('plantilla', 'Plantilla', 'p.png', 'image/png', 10, repeat('b', 64), 'x/p.png')
            """)
        assert rechaza(bd, """
            INSERT INTO archivos (tipo, titulo, nombre_archivo, tipo_mime, tamano_bytes, hash_sha256,
                                  ruta_almacenamiento)
            VALUES ('qr_pago', 'QR', 'q.pdf', 'application/pdf', 10, repeat('c', 64), 'x/q.pdf')
            """)


def test_la_base_solo_acepta_invitaciones_de_whatsapp_como_grupo(sistema):
    with sistema.como_aplicacion() as bd:
        assert rechaza(bd, "INSERT INTO enlaces (convocatoria_id, tipo, url) VALUES (%s, 'grupo_estudiantes', %s)",
                       (sistema.v5, "https://ejemplo.com/grupo"))
    sistema.enlaces.guardar_grupo(sistema.coordinador(), sistema.v5,
                                  "https://chat.whatsapp.com/AbCdEfGhIjKlMnOp?mode=ems")
    assert sistema.consulta("SELECT url FROM enlaces WHERE convocatoria_id = %s AND vigente", (sistema.v5,)) == [
        ("https://chat.whatsapp.com/AbCdEfGhIjKlMnOp",)]
    sistema.enlaces.retirar_grupo(sistema.coordinador(), sistema.v5)
    assert sistema.consulta("SELECT count(*) FROM enlaces WHERE convocatoria_id = %s AND vigente",
                            (sistema.v5,)) == [(0,)]


def test_el_qr_se_entrega_solo_mientras_su_medio_esta_habilitado(sistema):
    coordinador = sistema.coordinador()
    medio = sistema.qr.registrar(coordinador, ArchivoSubido("QR de prueba", "qr.png", PNG))
    [qr] = sistema.ficha().qrs
    archivo_id = int(qr.url.rsplit("/", 1)[1])
    assert sistema.descargas.buscar_archivo(archivo_id)[1] == "image/png"
    with sistema.como_aplicacion() as conexion:
        conexion.execute("UPDATE medios_pago SET habilitado = false WHERE id = %s", (medio,))
        conexion.commit()
    assert sistema.ficha().qrs == []
    assert sistema.descargas.buscar_archivo(archivo_id) is None
    sistema.qr.eliminar(coordinador, medio)
    assert sistema.consulta("SELECT vigente FROM archivos WHERE id = %s", (archivo_id,)) == [(False,)]


def test_el_formulario_retirado_deja_de_ofrecerse_y_vuelve_al_guardarlo(sistema):
    coordinador = sistema.coordinador()
    assert sistema.inscripcion_v5().formulario
    sistema.enlaces.retirar_institucional(coordinador, "formulario_inscripcion")
    assert sistema.inscripcion_v5().formulario is None
    sistema.enlaces.guardar_institucional(coordinador, "formulario_inscripcion", FORMULARIO)
    assert sistema.inscripcion_v5().formulario == FORMULARIO


def test_la_plantilla_de_un_requisito_llega_al_chat(sistema):
    coordinador = sistema.coordinador()
    plantilla = sistema.archivos.subir_institucional(coordinador, "plantilla",
                                                     ArchivoSubido("Carta de compromiso", "carta.pdf", PDF + b"c"))
    requisito = sistema.inscripcion.agregar_requisito(coordinador, None, DatosRequisito(
        "Carta de compromiso firmada", archivo_id=plantilla))
    datos = sistema.inscripcion_v5()
    [carta] = [r for r in datos.requisitos if r.documento == "Carta de compromiso firmada"]
    assert carta.plantilla == "Carta de compromiso"
    assert [a.url for a in datos.plantillas] == [f"/archivos/{plantilla}"]
    assert sistema.descargas.buscar_archivo(plantilla)[0] == "carta.pdf"
    # Retirada la plantilla, el requisito sigue, pero sin adjunto.
    _, requisitos = sistema.archivos.retirar(coordinador, plantilla)
    assert requisitos == ["Carta de compromiso firmada"]
    datos = sistema.inscripcion_v5()
    assert datos.plantillas == ()
    assert [r.plantilla for r in datos.requisitos if r.documento == "Carta de compromiso firmada"] == [None]
    sistema.inscripcion.eliminar_requisito(coordinador, requisito)


def test_un_archivo_retirado_no_se_borra_y_la_aplicacion_no_puede_borrarlo(sistema):
    with sistema.como_aplicacion() as bd:
        assert rechaza(bd, "DELETE FROM archivos")
    with pytest.raises(ReglaIncumplida, match="ya está retirado"):
        [(retirado,)] = sistema.consulta("SELECT id FROM archivos WHERE NOT vigente ORDER BY id LIMIT 1")
        sistema.archivos.retirar(sistema.coordinador(), retirado)
