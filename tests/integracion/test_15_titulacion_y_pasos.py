"""Migración 15 y cargas 10 y 11 (decisiones del 08/12/2026).

- Contactos institucionales de titulación y la guía de titulación como archivo.
- Pasos de inscripción por tipo de programa; los de titulación vía diplomado solo en
  los diplomados.
- Contador de mensajes por conversación.
- Robótica pasa a Ingeniería Mecatrónica; los horarios quedan en su propio campo.

Los datos de contacto reales están en datos/locales/ y no se cargan aquí: las pruebas
usan datos ficticios.
"""

import pytest
from fastapi import HTTPException

from app.adaptadores.entrada.http.archivos import crear_router_archivos
from app.adaptadores.salida.postgres.archivos import ArchivosPostgres
from app.adaptadores.salida.postgres.conexion import fabrica_conexiones
from app.adaptadores.salida.postgres.inscripcion import InscripcionPostgres
from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from scripts.migrar import conectar, leer_secuencia, migrar
from tests.integracion.conftest import rechaza

ROBOTICA = "Diplomado en Automatización y Robótica Industrial"
CIENCIA_DE_DATOS = "Diplomado en Ciencia de Datos y Machine Learning"
CIBERSEGURIDAD = "Diplomado en Ciberseguridad de Desarrollo y Operaciones"
SIG = "Diplomado en Sistemas Integrados de Gestión de Calidad, Seguridad y Medio Ambiente"

INSERTAR_CONTACTO = (
    "INSERT INTO contactos_institucionales (tipo_contacto_id, nombre, correo, telefono) "
    "VALUES ((SELECT id FROM tipos_contacto WHERE codigo = 'titulacion'), 'Persona de prueba', %s, %s)"
)


# --- Restricciones -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("correo", "telefono", "rechazado"),
    [
        ("persona@ejemplo.edu", "+59140000000", False),
        ("persona@ejemplo.edu", None, False),
        (None, "+59140000000", False),
        (None, None, True),  # sin ningún medio de contacto
        ("sin-arroba", None, True),
        (None, "40000000", True),  # sin formato internacional
    ],
)
def test_contactos_de_titulacion(bd, correo, telefono, rechazado):
    assert rechaza(bd, INSERTAR_CONTACTO, (correo, telefono)) == rechazado


def test_el_contacto_ya_no_guarda_interno_ni_orden(bd):
    # Migración 24: el interno es de uso administrativo (decisión 4); se listan en el
    # orden en que se registraron.
    columnas = {f[0] for f in bd.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'contactos_institucionales'")}
    assert columnas == {"id", "tipo_contacto_id", "nombre", "cargo", "correo", "telefono"}


def test_la_aplicacion_gestiona_los_contactos_desde_la_migracion_28(bd):
    # Hasta la 27 solo los leía (y la 27 le permitió borrarlos); la 28 le da crear y
    # editar, para que el coordinador los gestione desde el panel (etapa 5).
    puede = bd.execute(
        "SELECT has_table_privilege('chatbot_aplicacion', 'contactos_institucionales', 'SELECT'), "
        "has_table_privilege('chatbot_aplicacion', 'contactos_institucionales', 'INSERT'), "
        "has_table_privilege('chatbot_aplicacion', 'contactos_institucionales', 'UPDATE')"
    ).fetchone()
    assert puede == (True, True, True)


def _insertar_guia(bd, convocatoria_id=None, ruta="titulacion/guia.pdf", hash_="a" * 64):
    bd.execute(
        "INSERT INTO archivos (convocatoria_id, tipo, titulo, nombre_archivo, tipo_mime, "
        "tamano_bytes, hash_sha256, ruta_almacenamiento) "
        "VALUES (%s, 'guia_titulacion', 'Guía', 'guia.pdf', 'application/pdf', 10, %s, %s)",
        (convocatoria_id, hash_, ruta),
    )


def test_la_guia_de_titulacion_es_institucional_y_unica(bd):
    convocatoria = bd.execute("SELECT id FROM convocatorias LIMIT 1").fetchone()[0]
    with pytest.raises(Exception):
        with bd.transaction():
            _insertar_guia(bd, convocatoria)
    _insertar_guia(bd)
    with pytest.raises(Exception):
        with bd.transaction():
            _insertar_guia(bd, ruta="titulacion/otra.pdf", hash_="b" * 64)


def test_pasos_por_tipo_un_orden_por_tipo(bd):
    insertar = "INSERT INTO pasos_inscripcion (tipo_programa_id, orden, instruccion) VALUES (%s, 1, 'Paso.')"
    maestria = bd.execute("SELECT id FROM tipos_programa WHERE codigo = 'maestria'").fetchone()[0]
    assert not rechaza(bd, insertar, (maestria,))
    assert rechaza(bd, insertar, (maestria,))
    assert rechaza(bd, insertar, (999,))  # tipo inexistente


def test_el_contador_de_mensajes_no_es_negativo(bd):
    assert bd.execute(
        "SELECT column_default FROM information_schema.columns "
        "WHERE table_name = 'conversaciones' AND column_name = 'mensajes_en_contexto'"
    ).fetchone() == ("0",)
    bd.execute("INSERT INTO conversaciones (canal, identificador_externo) VALUES ('web', 'prueba-15')")
    assert rechaza(bd, "UPDATE conversaciones SET mensajes_en_contexto = -1 WHERE identificador_externo = 'prueba-15'")


# --- Cargas 10 y 11 -------------------------------------------------------------------------


def test_robotica_es_de_ingenieria_mecatronica(bd):
    fila = bd.execute(
        "SELECT ca.nombre, u.nombre FROM programas p "
        "JOIN carreras ca ON ca.id = p.carrera_id "
        "JOIN usuarios u ON u.id = ca.responsable_academico_id WHERE p.nombre = %s",
        (ROBOTICA,),
    ).fetchone()
    assert fila == ("Ingeniería Mecatrónica", "Gabriela Muñoz Pacheco")


@pytest.mark.parametrize("programa", [CIENCIA_DE_DATOS, ROBOTICA])
def test_el_horario_quedo_en_su_campo(bd, programa):
    horario, descripcion = bd.execute(
        "SELECT c.horario_general, c.descripcion_modalidad FROM convocatorias c "
        "JOIN programas p ON p.id = c.programa_id WHERE p.nombre = %s",
        (programa,),
    ).fetchone()
    assert horario
    assert horario not in descripcion
    assert "A lo largo del Diplomado" in descripcion


# --- Adaptadores contra la base --------------------------------------------------------------


@pytest.fixture(scope="module")
def base_15(crear_base):
    """Una base migrada propia, con datos confirmados que leen los adaptadores."""
    config, crear = crear_base
    nombre = crear()
    with conectar(config, nombre) as conexion:
        migrar(conexion, leer_secuencia(), salida=lambda _: None)
        ids = dict(conexion.execute(
            "SELECT p.nombre, c.id FROM convocatorias c JOIN programas p ON p.id = c.programa_id"
        ).fetchall())
        # SIG pasa a especialidad para probar los pasos por tipo de programa.
        conexion.execute("UPDATE programas SET tipo_programa_id = (SELECT id FROM tipos_programa "
                         "WHERE codigo = 'especialidad') WHERE nombre = %s", (SIG,))
        conexion.execute(
            "INSERT INTO pasos_inscripcion (tipo_programa_id, orden, instruccion) "
            "VALUES ((SELECT id FROM tipos_programa WHERE codigo = 'especialidad'), 1, "
            "'Paso propio de las especialidades.')"
        )
        conexion.execute(INSERTAR_CONTACTO, ("uno@ejemplo.edu", "+59140000000"))
        _insertar_guia(conexion)
        guia = conexion.execute("SELECT id FROM archivos WHERE tipo = 'guia_titulacion'").fetchone()[0]
    conectar_app = fabrica_conexiones(config.postgres_host, config.postgres_puerto, nombre,
                                      config.postgres_usuario, config.postgres_contrasena)
    return conectar_app, ids, guia


@pytest.mark.parametrize(
    ("programa", "contacto"),
    [
        (CIBERSEGURIDAD, "Yanina Galaburda"),
        (ROBOTICA, "Gabriela Muñoz Pacheco"),
        (CIENCIA_DE_DATOS, "Willman García"),  # sin responsable: el coordinador
    ],
)
def test_contacto_de_cada_programa(base_15, programa, contacto):
    conectar_app, ids, _ = base_15
    ficha = OfertaPostgres(conectar_app).buscar_ficha(ids[programa])
    assert ficha.contacto.nombre == contacto


def test_los_pasos_dependen_del_tipo_de_programa(base_15):
    conectar_app, ids, _ = base_15
    catalogo = InscripcionPostgres(conectar_app)

    diplomado = catalogo.buscar_inscripcion(ids[CIBERSEGURIDAD])
    assert [p.orden for p in diplomado.pasos] == [3, 5, 6]  # los generales
    assert diplomado.pasos_titulacion  # Sistemas tiene pasos de titulación

    especialidad = catalogo.buscar_inscripcion(ids[SIG])
    assert [p.instruccion for p in especialidad.pasos] == ["Paso propio de las especialidades."]
    assert especialidad.pasos_titulacion == []  # solo los diplomados


def test_titulacion_con_la_guia_y_los_contactos(base_15):
    conectar_app, _, guia = base_15
    titulacion = InscripcionPostgres(conectar_app, "http://servidor/archivos").buscar_titulacion()
    assert titulacion.guia.url == f"http://servidor/archivos/{guia}"
    assert (titulacion.guia.nombre_archivo, titulacion.guia.tipo_mime, titulacion.guia.tamano_bytes) == (
        "guia.pdf", "application/pdf", 10)
    assert [(c.nombre, c.telefono) for c in titulacion.contactos] == [("Persona de prueba", "+59140000000")]


def test_la_ruta_de_archivos_entrega_solo_lo_que_existe(base_15, tmp_path):
    conectar_app, _, guia = base_15
    (tmp_path / "titulacion").mkdir()
    (tmp_path / "titulacion" / "guia.pdf").write_bytes(b"%PDF-prueba")
    router = crear_router_archivos(ArchivosPostgres(conectar_app), tmp_path)
    entregar = router.routes[0].endpoint

    respuesta = entregar(guia)
    assert respuesta.media_type == "application/pdf"
    assert str(respuesta.path).endswith("guia.pdf")
    with pytest.raises(HTTPException):
        entregar(guia + 1000)
