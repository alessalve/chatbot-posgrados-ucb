"""Migración 24: configuración institucional simplificada."""

from contextlib import nullcontext

import pytest

from app.adaptadores.salida.postgres.oferta import OfertaPostgres
from app.aplicacion.consultas.ficha import describir_inversion
from tests.integracion.conftest import rechaza

CIBERSEGURIDAD = "Diplomado en Ciberseguridad de Desarrollo y Operaciones"


def convocatoria(bd, programa=CIBERSEGURIDAD):
    return bd.execute(
        "SELECT c.id FROM convocatorias c JOIN programas p ON p.id = c.programa_id WHERE p.nombre = %s",
        (programa,)).fetchone()[0]


def archivo(bd, tipo, convocatoria_id=None, ruta="prueba/archivo.png", hash_="b" * 64):
    return bd.execute(
        "INSERT INTO archivos (convocatoria_id, tipo, titulo, nombre_archivo, tipo_mime, tamano_bytes, "
        "hash_sha256, ruta_almacenamiento) VALUES (%s, %s, 'Archivo', 'archivo.png', 'image/png', 10, %s, %s) "
        "RETURNING id", (convocatoria_id, tipo, hash_, ruta)).fetchone()[0]


# --- La sede es de la convocatoria ------------------------------------------------------------


def test_la_sede_paso_a_la_convocatoria(bd):
    assert {f[0] for f in bd.execute("SELECT sede FROM convocatorias")} == {"Cochabamba"}
    assert bd.execute("SELECT count(*) FROM information_schema.columns "
                      "WHERE table_name = 'programas' AND column_name = 'sede'").fetchone()[0] == 0
    assert rechaza(bd, "UPDATE convocatorias SET sede = '  '")


# --- Plan de pago -------------------------------------------------------------------------------


def test_un_plan_con_solo_el_precio_total_se_publica_asi(bd):
    id_ = convocatoria(bd)
    bd.execute("UPDATE planes_pago SET pago_inicial = NULL, cantidad_cuotas = NULL, monto_cuota = NULL, "
               "requiere_pago_inicial_para_inscripcion = false WHERE convocatoria_id = %s", (id_,))
    ficha = OfertaPostgres(lambda: nullcontext(bd)).buscar_ficha(id_)
    assert "• Regular: Bs 4.300,00 en total." in describir_inversion(ficha).texto


def test_el_plan_se_identifica_por_su_convocatoria(bd):
    clave = bd.execute(
        "SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid "
        "AND a.attnum = ANY(i.indkey) WHERE i.indrelid = 'planes_pago'::regclass AND i.indisprimary"
    ).fetchall()
    assert clave == [("convocatoria_id",)]


# --- Medios de pago y archivos -----------------------------------------------------------------


def test_la_cuenta_institucional_se_sigue_mostrando(bd):
    ficha = OfertaPostgres(lambda: nullcontext(bd)).buscar_ficha(convocatoria(bd))
    assert len(ficha.cuentas) == 1


def test_un_qr_de_pago_solo_apunta_a_un_archivo_qr(bd):
    insertar = "INSERT INTO medios_pago (tipo, archivo_id) VALUES ('qr', %s)"
    guia = archivo(bd, "documento_informativo", ruta="prueba/guia.png")
    assert rechaza(bd, insertar, (guia,))
    assert not rechaza(bd, insertar, (archivo(bd, "qr_pago", ruta="prueba/qr.png", hash_="d" * 64),))


@pytest.mark.parametrize(
    ("tipo", "con_convocatoria", "rechazado"),
    [
        ("brochure", True, False), ("brochure", False, True),  # siempre de una convocatoria
        ("afiche", True, False), ("afiche", False, True),
        ("documento_informativo", True, False), ("documento_informativo", False, False),
        ("qr_pago", False, False), ("qr_pago", True, True),  # institucional
        ("plantilla", True, True), ("imagen", True, True), ("guia", True, True),  # tipos anteriores
    ],
)
def test_alcance_de_cada_tipo_de_archivo(bd, tipo, con_convocatoria, rechazado):
    id_ = convocatoria(bd) if con_convocatoria else None
    assert rechaza(bd, "INSERT INTO archivos (convocatoria_id, tipo, titulo, nombre_archivo, tipo_mime, "
                       "tamano_bytes, hash_sha256, ruta_almacenamiento) "
                       "VALUES (%s, %s, 'X', 'x.png', 'image/png', 10, %s, 'prueba/x.png')",
                   (id_, tipo, "c" * 64)) == rechazado


# --- Pasos, requisitos y contactos --------------------------------------------------------------


def test_pasos_y_requisitos_con_su_nombre_nuevo(bd):
    assert bd.execute("SELECT to_regclass('pasos_procedimiento'), to_regclass('requisitos_documentos')"
                      ).fetchone() == (None, None)
    assert bd.execute("SELECT count(*) FROM pasos_inscripcion").fetchone()[0] == 3
    assert bd.execute("SELECT count(*) FROM requisitos_inscripcion").fetchone()[0] == 5


def test_un_requisito_no_se_repite_aunque_cambien_mayusculas(bd):
    assert rechaza(bd, "INSERT INTO requisitos_inscripcion (documento) VALUES ('documento de identidad ')")


@pytest.mark.parametrize(
    "tabla", ["pasos_inscripcion", "requisitos_inscripcion", "pasos_titulacion_diplomado",
              "contactos_institucionales", "descuentos"])
def test_lo_que_ya_no_rige_se_borra(bd, tabla):
    assert bd.execute("SELECT count(*) FROM information_schema.columns "
                      "WHERE table_name = %s AND column_name = 'vigente'", (tabla,)).fetchone()[0] == 0


@pytest.mark.parametrize("tabla", ["descuentos", "pasos_inscripcion", "requisitos_inscripcion",
                                   "pasos_titulacion_diplomado"])
def test_la_aplicacion_puede_borrar_lo_que_ya_no_rige(bd, tabla):
    assert bd.execute("SELECT has_table_privilege('chatbot_aplicacion', %s, 'DELETE')", (tabla,)).fetchone() == (True,)
