"""Migración 11 y adaptadores de interesados y conversaciones contra PostgreSQL."""

import pytest

from app.adaptadores.salida.postgres.conexion import fabrica_conexiones
from app.adaptadores.salida.postgres.conversaciones import RegistroConversacionesPostgres
from app.adaptadores.salida.postgres.interesados import InteresadosPostgres
from scripts.migrar import conectar, leer_secuencia, migrar
from tests.integracion.conftest import rechaza


def test_nueva_pregunta_pendiente_y_estado_derivada(bd):
    conversacion = bd.execute(
        "INSERT INTO conversaciones (canal, identificador_externo, pendiente, temas_pendientes) "
        "VALUES ('web', 'sesion-11', 'datos_contacto', '{derivacion}') RETURNING id"
    ).fetchone()[0]
    assert not rechaza(bd, "INSERT INTO mensajes (conversacion_id, direccion, texto, estado_respuesta) "
                           "VALUES (%s, 'saliente', 'Derivé tu consulta…', 'derivada')", (conversacion,))
    assert rechaza(bd, "UPDATE conversaciones SET pendiente = 'otra_cosa' WHERE id = %s", (conversacion,))


@pytest.fixture(scope="module")
def adaptadores(crear_base):
    config, crear = crear_base
    nombre = crear()
    with conectar(config, nombre) as conexion:
        migrar(conexion, leer_secuencia(), salida=lambda _: None)
    conectar_app = fabrica_conexiones(config.postgres_host, config.postgres_puerto, nombre,
                                      config.postgres_usuario, config.postgres_contrasena)
    with conectar_app() as conexion:
        convocatoria = conexion.execute("SELECT id FROM convocatorias LIMIT 1").fetchone()[0]
    return InteresadosPostgres(conectar_app), RegistroConversacionesPostgres(conectar_app), conectar_app, convocatoria


def test_un_numero_repetido_actualiza_en_lugar_de_duplicar(adaptadores):
    interesados, _, conectar_app, _ = adaptadores
    primero = interesados.guardar_contacto("Ana", "+59100000011", "web")
    segundo = interesados.guardar_contacto("Ana Pérez", "+59100000011", "web")
    assert primero == segundo
    with conectar_app() as conexion:
        assert conexion.execute("SELECT nombres, version FROM interesados WHERE id = %s", (primero,)).fetchone() == ("Ana Pérez", 2)


def test_el_interes_no_se_duplica_y_se_actualiza_con_lo_ultimo_que_pidio(adaptadores):
    interesados, _, conectar_app, convocatoria = adaptadores
    persona = interesados.guardar_contacto("Luis", "+59100000012", "whatsapp")

    def intereses():
        with conectar_app() as conexion:
            return conexion.execute(
                "SELECT momento, convocatoria_id, perfil, version FROM intereses WHERE interesado_id = %s",
                (persona,),
            ).fetchall()

    interesados.registrar_interes(persona, convocatoria, "alumni", "actual")
    interesados.registrar_interes(persona, convocatoria, None, "actual")  # igual: no cambia ni la versión
    assert intereses() == [("actual", convocatoria, "alumni", 1)]
    interesados.registrar_interes(persona, convocatoria, None, "futura")  # «avísenme de la próxima»
    assert intereses() == [("futura", None, "alumni", 2)]  # el futuro no guarda convocatoria


def test_la_conversacion_guarda_a_la_persona_y_sus_consultas_se_vinculan(adaptadores):
    interesados, registro, conectar_app, convocatoria = adaptadores
    conversacion = registro.abrir("web", "sesion-integracion-11")
    assert (conversacion.canal, conversacion.identificador, conversacion.interesado_id) == ("web", "sesion-integracion-11", None)

    mensaje = registro.guardar_mensaje(conversacion.id, "entrante", "¿qué nivel de Python necesito?")
    consulta = interesados.crear_consulta(conversacion.id, mensaje, None, convocatoria, "¿qué nivel de Python necesito?",
                                          {"temas": ["contenido"]}, "fuera_de_limite", "academica")
    persona = interesados.guardar_contacto("Eva", "+59100000013", "web")
    assert interesados.vincular_consultas(conversacion.id, persona) == 1

    conversacion.identificar(persona)
    registro.actualizar(conversacion)
    assert registro.abrir("web", "sesion-integracion-11").interesado_id == persona
    with conectar_app() as conexion:
        fila = conexion.execute(
            "SELECT interesado_id, mensaje_id, estado, contexto FROM consultas_pendientes WHERE id = %s", (consulta,)
        ).fetchone()
    assert fila == (persona, mensaje, "abierta", {"temas": ["contenido"]})
