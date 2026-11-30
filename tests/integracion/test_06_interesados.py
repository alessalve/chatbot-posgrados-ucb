"""Restricciones de la migración 06: publicación, interesados y consultas derivadas.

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
    assert rechaza(bd, "INSERT INTO programas (nombre, tipo) VALUES ('Sin departamento', 'diplomado')")


def test_la_convocatoria_admite_borrador(bd, ids):
    assert not rechaza(bd, "UPDATE convocatorias SET estado_oferta = 'borrador' WHERE id = %s", (ids["convocatoria"],))
    assert rechaza(bd, "UPDATE convocatorias SET estado_oferta = 'publicada' WHERE id = %s", (ids["convocatoria"],))


def test_una_convocatoria_no_se_copia_de_si_misma(bd, ids):
    assert rechaza(bd, "UPDATE convocatorias SET copiada_de_id = id WHERE id = %s", (ids["convocatoria"],))


def test_los_modulos_de_la_v5_tienen_fuente(bd):
    assert bd.execute("SELECT count(*) FROM modulos WHERE fuente_id IS NULL").fetchone()[0] == 0


def test_moneda_en_formato_iso(bd):
    assert rechaza(bd, "UPDATE planes_pago SET moneda = 'Bs'")


# --- Interesados ---------------------------------------------------------------------


@pytest.mark.parametrize("telefono", ["70000000", "+591 7000 0000", "+0123456789", ""])
def test_telefono_en_formato_internacional(bd, telefono):
    assert rechaza(
        bd, "INSERT INTO interesados (nombres, telefono, canal_origen) VALUES ('X', %s, 'web')", (telefono,)
    )


def test_registrar_datos_entregados_guarda_cuando_y_canal(bd):
    id_ = nuevo_interesado(bd)
    canal, entregados = bd.execute(
        "SELECT canal_origen, datos_entregados_en FROM interesados WHERE id = %s", (id_,)
    ).fetchone()
    assert canal == "web" and entregados is not None


def test_telefono_unico(bd):
    nuevo_interesado(bd)
    assert rechaza(bd, "INSERT INTO interesados (nombres, telefono, canal_origen) VALUES ('Otra', %s, 'web')", (TELEFONO,))


def test_interes_actual_exige_convocatoria(bd, ids):
    persona = nuevo_interesado(bd)
    assert rechaza(
        bd, "INSERT INTO intereses (interesado_id, programa_id, momento) VALUES (%s, %s, 'actual')",
        (persona, ids["programa"]),
    )
    assert not rechaza(
        bd, "INSERT INTO intereses (interesado_id, programa_id, momento) VALUES (%s, %s, 'futura')",
        (persona, ids["programa"]),
    )


def test_interes_con_convocatoria_de_otro_programa_se_rechaza(bd, ids):
    persona = nuevo_interesado(bd)
    otro = bd.execute(
        "INSERT INTO programas (nombre, tipo, departamento_id) "
        "SELECT 'Programa de prueba', 'diplomado', departamento_id FROM programas WHERE id = %s RETURNING id",
        (ids["programa"],),
    ).fetchone()[0]
    assert rechaza(
        bd,
        "INSERT INTO intereses (interesado_id, programa_id, convocatoria_id, momento) VALUES (%s, %s, %s, 'actual')",
        (persona, otro, ids["convocatoria"]),
    )


def test_un_solo_interes_abierto_por_programa(bd, ids):
    persona = nuevo_interesado(bd)
    insertar = "INSERT INTO intereses (interesado_id, programa_id, momento, estado) VALUES (%s, %s, 'futura', %s)"
    bd.execute(insertar, (persona, ids["programa"], "nuevo"))
    assert rechaza(bd, insertar, (persona, ids["programa"], "contactado"))
    # Un interés cerrado no impide registrar uno nuevo más adelante.
    assert not rechaza(bd, insertar, (persona, ids["programa"], "descartado"))


def test_borrar_a_una_persona_borra_sus_intereses_y_desvincula_conversaciones(bd, ids):
    persona = nuevo_interesado(bd)
    bd.execute("INSERT INTO intereses (interesado_id, programa_id, momento) VALUES (%s, %s, 'futura')",
               (persona, ids["programa"]))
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


def nueva_conversacion(bd):
    return bd.execute(
        "INSERT INTO conversaciones (canal, identificador_externo) VALUES ('web', 'sesion-prueba-09') RETURNING id"
    ).fetchone()[0]


@pytest.mark.parametrize("motivo", ["sin_evidencia", "academica", "otro"])
def test_motivos_de_derivacion(bd, motivo):
    assert rechaza(
        bd, "INSERT INTO consultas_pendientes (conversacion_id, pregunta, motivo, area) VALUES (%s, '¿?', %s, 'general')",
        (nueva_conversacion(bd), motivo),
    )


def test_cierre_coherente_de_una_consulta(bd):
    conversacion = nueva_conversacion(bd)
    insertar = ("INSERT INTO consultas_pendientes (conversacion_id, pregunta, motivo, area, estado, resuelta_en) "
                "VALUES (%s, '¿Qué nivel de Python necesito?', 'fuera_de_limite', 'academica', %s, %s)")
    assert rechaza(bd, insertar, (conversacion, "resuelta", None))  # resuelta sin fecha
    assert rechaza(bd, "INSERT INTO consultas_pendientes (conversacion_id, pregunta, motivo, area, estado, resuelta_en) "
                       "VALUES (%s, 'x', 'atencion_humana', 'general', 'abierta', now())", (conversacion,))
    assert not rechaza(bd, insertar.replace("%s, %s)", "%s, now())"), (conversacion, "resuelta"))


def test_solo_se_depura_una_consulta_cerrada(bd):
    assert rechaza(
        bd, "INSERT INTO consultas_pendientes (conversacion_id, motivo, area, depurada_en) "
            "VALUES (%s, 'atencion_humana', 'general', now())", (nueva_conversacion(bd),),
    )
