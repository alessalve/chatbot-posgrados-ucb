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
    # Migración 25: la revisión la lleva la base y solo cambia si cambian los datos.
    assert interesados.guardar_contacto("Ana Pérez", "+59100000011", "web") == primero
    with conectar_app() as conexion:
        assert conexion.execute("SELECT nombres, revision FROM interesados WHERE id = %s", (primero,)).fetchone() == ("Ana Pérez", 2)


def test_dejar_los_datos_registra_el_consentimiento_de_seguimiento(adaptadores):
    interesados, _, conectar_app, _ = adaptadores
    persona = interesados.guardar_contacto("Rosa", "+59100000013", "web")
    with conectar_app() as conexion:
        assert conexion.execute(
            "SELECT finalidad, origen, retirado_en FROM consentimientos_contacto WHERE interesado_id = %s", (persona,)
        ).fetchall() == [("seguimiento", "chat", None)]
        conexion.execute("UPDATE consentimientos_contacto SET retirado_en = now() WHERE interesado_id = %s", (persona,))
    interesados.guardar_contacto("Rosa", "+59100000013", "web")  # vuelve a dejar sus datos
    with conectar_app() as conexion:
        assert conexion.execute(
            "SELECT retirado_en FROM consentimientos_contacto WHERE interesado_id = %s", (persona,)
        ).fetchone() == (None,)


def test_el_interes_actual_y_el_futuro_se_registran_una_vez_cada_uno(adaptadores):
    interesados, _, conectar_app, convocatoria = adaptadores
    persona = interesados.guardar_contacto("Luis", "+59100000012", "whatsapp")
    with conectar_app() as conexion:
        programa = conexion.execute("SELECT programa_id FROM convocatorias WHERE id = %s", (convocatoria,)).fetchone()[0]

    def intereses():
        with conectar_app() as conexion:
            return conexion.execute(
                "SELECT i.convocatoria_id, i.programa_futuro_id, p.codigo, i.revision FROM intereses i "
                "LEFT JOIN perfiles_postulante p ON p.id = i.perfil_id WHERE i.interesado_id = %s ORDER BY i.id",
                (persona,),
            ).fetchall()

    interesados.registrar_interes(persona, convocatoria, "alumni", "actual")
    interesados.registrar_interes(persona, convocatoria, None, "actual")  # igual: no cambia ni la revisión
    assert intereses() == [(convocatoria, None, "alumni", 1)]
    # Migración 25: «avísenme de la próxima» es otro interés, en el programa (la versión
    # futura todavía no existe).
    interesados.registrar_interes(persona, convocatoria, None, "futura")
    assert intereses() == [(convocatoria, None, "alumni", 1), (None, programa, None, 1)]
    # Si estaba descartado y vuelve a interesarse, se reactiva la misma fila.
    with conectar_app() as conexion:
        conexion.execute("UPDATE intereses SET estado = 'descartado' WHERE convocatoria_id = %s AND interesado_id = %s",
                         (convocatoria, persona))
    interesados.registrar_interes(persona, convocatoria, None, "actual")
    with conectar_app() as conexion:
        assert conexion.execute("SELECT estado, revision FROM intereses WHERE convocatoria_id = %s AND interesado_id = %s",
                                (convocatoria, persona)).fetchone() == ("nuevo", 3)


def test_la_conversacion_guarda_a_la_persona(adaptadores):
    interesados, registro, _, _ = adaptadores
    conversacion = registro.abrir("web", "sesion-integracion-11")
    assert (conversacion.canal, conversacion.identificador, conversacion.interesado_id) == ("web", "sesion-integracion-11", None)

    persona = interesados.guardar_contacto("Eva", "+59100000013", "web")
    conversacion.identificar(persona)
    registro.actualizar(conversacion)
    assert registro.abrir("web", "sesion-integracion-11").interesado_id == persona


def test_ya_no_existen_las_consultas_pendientes(adaptadores):
    _, _, conectar_app, _ = adaptadores
    with conectar_app() as conexion:
        assert conexion.execute("SELECT to_regclass('consultas_pendientes')").fetchone()[0] is None


# --- Vigencia del contexto (24 horas desde el último mensaje) --------------------------


def _conversacion_con_contexto(registro, conectar_app, convocatoria, sesion, horas_sin_mensajes):
    conversacion = registro.abrir("web", sesion)
    conversacion.convocatoria_id = convocatoria
    conversacion.perfil = "alumni"
    conversacion.preguntar("perfil", ["inscripcion"], "¿cómo me inscribo?")
    registro.actualizar(conversacion)
    with conectar_app() as conexion:
        conexion.execute(
            "UPDATE conversaciones SET ultimo_mensaje_en = now() - make_interval(hours => %s) WHERE id = %s",
            (horas_sin_mensajes, conversacion.id),
        )
    return conversacion.id


def test_despues_de_24_horas_se_olvida_el_programa_y_el_perfil(adaptadores):
    interesados, registro, conectar_app, convocatoria = adaptadores
    persona = interesados.guardar_contacto("Lía", "+59100000014", "web")
    id_ = _conversacion_con_contexto(registro, conectar_app, convocatoria, "sesion-vencida-11", 25)
    with conectar_app() as conexion:
        conexion.execute("UPDATE conversaciones SET interesado_id = %s WHERE id = %s", (persona, id_))

    conversacion = registro.abrir("web", "sesion-vencida-11")
    assert conversacion.id == id_  # la misma conversación, sin el contexto viejo
    assert (conversacion.convocatoria_id, conversacion.perfil, conversacion.pendiente) == (None, None, None)
    assert conversacion.texto_pendiente is None and conversacion.temas_pendientes == []
    assert conversacion.interesado_id == persona  # la persona se conserva

    registro.actualizar(conversacion)  # lo hace el mismo mensaje: queda guardado
    with conectar_app() as conexion:
        assert conexion.execute(
            "SELECT convocatoria_id, perfil_id FROM conversaciones WHERE id = %s", (id_,)
        ).fetchone() == (None, None)


def test_antes_de_24_horas_se_conserva_el_contexto(adaptadores):
    _, registro, conectar_app, convocatoria = adaptadores
    _conversacion_con_contexto(registro, conectar_app, convocatoria, "sesion-vigente-11", 23)
    conversacion = registro.abrir("web", "sesion-vigente-11")
    assert (conversacion.convocatoria_id, conversacion.perfil, conversacion.pendiente) == (convocatoria, "alumni", "perfil")
