"""Restricciones de la migración 06: publicación e interesados.

La tabla consultas_pendientes, también de la 06, se eliminó en la migración 21.

Cada prueba intenta un caso que el modelo debe rechazar (o aceptar) y la base de
datos lo decide; nada depende del código de la aplicación.
"""

import pytest

from tests.integracion.conftest import rechaza

TELEFONO = "+59100000001"  # ficticio: el prefijo 591 0 no se asigna a celulares


@pytest.fixture
def ids(bd):
    programa, convocatoria = bd.execute(
        "SELECT p.id, c.id FROM programas p JOIN convocatorias c ON c.programa_id = p.id LIMIT 1"
    ).fetchone()
    return {"programa": programa, "convocatoria": convocatoria}


def nuevo_interesado(bd, telefono=TELEFONO):
    return bd.execute(
        "INSERT INTO interesados (nombres, telefono, canal_origen) VALUES ('Persona de prueba', %s, 'web') RETURNING id",
        (telefono,),
    ).fetchone()[0]


# --- Programas y convocatorias -------------------------------------------------------


def test_un_programa_exige_departamento(bd):
    assert rechaza(bd, "INSERT INTO programas (nombre, tipo_programa_id) VALUES ('Sin departamento', 1)")


def test_la_convocatoria_admite_borrador(bd, ids):
    assert not rechaza(bd, "UPDATE convocatorias SET estado_oferta = 'borrador' WHERE id = %s", (ids["convocatoria"],))
    assert rechaza(bd, "UPDATE convocatorias SET estado_oferta = 'publicada' WHERE id = %s", (ids["convocatoria"],))


def test_una_convocatoria_nueva_empieza_en_borrador(bd, ids):
    # Migración 25: recién creada e incompleta, no debe verse en el chat.
    nueva = bd.execute(
        "INSERT INTO convocatorias (programa_id, numero_version, sede) VALUES (%s, 99, 'Cochabamba') "
        "RETURNING estado_oferta", (ids["programa"],)).fetchone()[0]
    assert nueva == "borrador"


def test_moneda_en_formato_iso(bd):
    assert rechaza(bd, "UPDATE planes_pago SET moneda = 'Bs'")


# --- Interesados ---------------------------------------------------------------------


@pytest.mark.parametrize("telefono", ["70000000", "+591 7000 0000", "+0123456789", ""])
def test_telefono_en_formato_internacional(bd, telefono):
    assert rechaza(
        bd, "INSERT INTO interesados (nombres, telefono, canal_origen) VALUES ('X', %s, 'web')", (telefono,)
    )


def test_registrar_datos_guarda_cuando_y_canal(bd):
    # Migración 25: creado_en es también cuándo entregó sus datos.
    id_ = nuevo_interesado(bd)
    canal, creado = bd.execute("SELECT canal_origen, creado_en FROM interesados WHERE id = %s", (id_,)).fetchone()
    assert canal == "web" and creado is not None


def test_telefono_unico(bd):
    nuevo_interesado(bd)
    assert rechaza(bd, "INSERT INTO interesados (nombres, telefono, canal_origen) VALUES ('Otra', %s, 'web')", (TELEFONO,))


INTERES = "INSERT INTO intereses (interesado_id, convocatoria_id, programa_futuro_id, estado) VALUES (%s, %s, %s, %s)"


def test_el_interes_es_actual_o_futuro_nunca_ambos(bd, ids):
    persona = nuevo_interesado(bd)
    assert rechaza(bd, INTERES, (persona, None, None, "nuevo"))
    assert rechaza(bd, INTERES, (persona, ids["convocatoria"], ids["programa"], "nuevo"))
    assert not rechaza(bd, INTERES, (persona, ids["convocatoria"], None, "nuevo"))  # versión actual
    assert not rechaza(bd, INTERES, (persona, None, ids["programa"], "nuevo"))  # versión futura


def test_un_interes_por_persona_y_convocatoria_y_uno_por_programa_futuro(bd, ids):
    persona = nuevo_interesado(bd)
    bd.execute(INTERES, (persona, ids["convocatoria"], None, "nuevo"))
    assert rechaza(bd, INTERES, (persona, ids["convocatoria"], None, "descartado"))
    bd.execute(INTERES, (persona, None, ids["programa"], "nuevo"))
    assert rechaza(bd, INTERES, (persona, None, ids["programa"], "contactado"))


def test_el_estado_inscrito_ya_no_existe(bd, ids):
    # Que alguien se inscribió lo dice la tabla de inscripciones.
    assert rechaza(bd, INTERES, (nuevo_interesado(bd), ids["convocatoria"], None, "inscrito"))


def test_borrar_a_una_persona_borra_sus_intereses_y_desvincula_conversaciones(bd, ids):
    persona = nuevo_interesado(bd)
    bd.execute(INTERES, (persona, None, ids["programa"], "nuevo"))
    conversacion = bd.execute(
        "INSERT INTO conversaciones (canal, identificador_externo, interesado_id) VALUES ('web', 'sesion-prueba-06', %s) RETURNING id",
        (persona,),
    ).fetchone()[0]
    bd.execute("DELETE FROM interesados WHERE id = %s", (persona,))
    assert bd.execute("SELECT count(*) FROM intereses WHERE interesado_id = %s", (persona,)).fetchone()[0] == 0
    assert bd.execute("SELECT interesado_id FROM conversaciones WHERE id = %s", (conversacion,)).fetchone()[0] is None


# --- Retención -----------------------------------------------------------------------


def test_una_conversacion_abierta_exige_identificador(bd):
    assert rechaza(bd, "INSERT INTO conversaciones (canal) VALUES ('web')")


def test_depurar_una_conversacion_exige_cerrarla_y_quitar_el_identificador(bd):
    id_ = bd.execute(
        "INSERT INTO conversaciones (canal, identificador_externo) VALUES ('web', 'sesion-prueba-07') RETURNING id"
    ).fetchone()[0]
    assert rechaza(bd, "UPDATE conversaciones SET depurada_en = now() WHERE id = %s", (id_,))
    assert not rechaza(
        bd,
        "UPDATE conversaciones SET cerrada_en = now(), identificador_externo = NULL, depurada_en = now() WHERE id = %s",
        (id_,),
    )


def test_el_texto_de_un_mensaje_solo_falta_si_se_depuro(bd):
    conversacion = bd.execute(
        "INSERT INTO conversaciones (canal, identificador_externo) VALUES ('web', 'sesion-prueba-08') RETURNING id"
    ).fetchone()[0]
    insertar = "INSERT INTO mensajes (conversacion_id, direccion, texto, depurado_en) VALUES (%s, 'entrante', %s, %s)"
    assert rechaza(bd, insertar, (conversacion, None, None))
    assert not rechaza(bd, "INSERT INTO mensajes (conversacion_id, direccion, texto, depurado_en) "
                           "VALUES (%s, 'entrante', NULL, now())", (conversacion,))


# --- Consultas derivadas ---------------------------------------------------------------


# Las pruebas de consultas_pendientes se quitaron con la tabla (migración 21).
