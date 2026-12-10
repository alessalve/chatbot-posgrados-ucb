"""Derivación de consultas a una persona y registro de interesados desde el chat.

Desde el 08/12/2026, una consulta que el chat no puede responder no se deriva: se
dice que está fuera de su alcance y se entrega el contacto. Solo se deriva (y se
piden los datos) cuando la persona pide hablar con alguien."""

import pytest

from app.aplicacion.chat.interpretacion import declina_datos, extraer_nombre, extraer_telefono
from app.aplicacion.chat.seguimiento import NO_GUARDADO, RESPONDERA
from app.aplicacion.consultas.contacto import fuera_de_alcance
from app.dominio.academico import RedaccionAcademica
from tests.test_conversacion import CONTACTO, Interesados, Registro, charlar, servicios


class GeneradorSinRespaldo:
    """Qwen indica que las descripciones no responden la pregunta."""

    def redactar(self, pregunta, fichas):
        return RedaccionAcademica(False, 0, "", "")


def s_con(registro=None):
    return servicios(similitud=0.5, generador=GeneradorSinRespaldo(), registro=registro or Registro(),
                     interesados=Interesados())


# --- Lectura de los datos de contacto -------------------------------------------------------


@pytest.mark.parametrize(("texto", "telefono"), [
    ("71234567", "+59171234567"),
    ("mi celular es 7123-4567", "+59171234567"),
    ("+591 61234567", "+59161234567"),
    ("591 71234567", "+59171234567"),
    ("+54 9 11 1234 5678", "+5491112345678"),
    ("12345678", None),  # 8 dígitos que no son un celular boliviano
    ("123", None),
])
def test_extraer_telefono(texto, telefono):
    assert extraer_telefono(texto) == telefono


@pytest.mark.parametrize(("texto", "nombre"), [
    ("Ana Pérez 71234567", "Ana Pérez"),
    ("me llamo María José, mi número es 71234567", "María José"),
    ("Juan de la Cruz", "Juan de la Cruz"),
    ("¿y los docentes?", None),  # una pregunta no es un nombre
    ("cuánto cuesta", None),  # un tema reconocido tampoco
    ("soy egresado", None),
    ("gracias", None),
])
def test_extraer_nombre(texto, nombre):
    assert extraer_nombre(texto) == nombre


def test_declinar():
    assert declina_datos("no, gracias") and declina_datos("prefiero no")
    assert not declina_datos("Noemí Rojas 71234567")


# --- Derivación ---------------------------------------------------------------------------------


def test_consulta_sin_respaldo_da_el_contacto_sin_derivar():
    s = s_con()
    (r,) = charlar(s, "¿qué nivel de Python necesito?")
    assert r.estado == "informacion_insuficiente"
    assert fuera_de_alcance(CONTACTO) in r.respuesta
    assert "celular" not in r.respuesta  # no se piden datos
    assert s.interesados.consultas == []


def test_pedir_una_persona_deriva_con_el_contacto_y_pide_los_datos():
    s = s_con()
    (r,) = charlar(s, "quiero hablar con una persona")
    assert r.temas == ["atencion_humana"]
    assert r.estado == "derivada"
    assert r.respuesta.startswith("Puedes comunicarte con Yanina Galaburda")
    assert "Si me dejas tu nombre y tu número de celular, registro tus datos en la lista de personas interesadas." in r.respuesta
    # No se promete que alguien responderá desde el panel.
    assert "te escribirán" not in r.respuesta.lower()
    (consulta,) = s.interesados.consultas
    assert (consulta["motivo"], consulta["area"]) == ("atencion_humana", "general")
    assert consulta["pregunta"] == "quiero hablar con una persona"
    assert consulta["mensaje_id"] is not None  # el mensaje entrante de origen


def test_al_dar_los_datos_se_registra_y_se_vincula_la_consulta():
    s = s_con()
    _, r = charlar(s, "quiero hablar con una persona", "Ana Pérez 71234567")
    assert r.respuesta.startswith("¡Gracias, Ana Pérez! Registré tus datos (+591 71234567) en la lista de personas interesadas.")
    assert s.interesados.contactos["+59171234567"]["nombres"] == "Ana Pérez"
    assert s.interesados.consultas[0]["interesado_id"] == 1
    assert s.interesados.intereses == [(1, 1, None, "actual")]


def test_si_ya_dejo_sus_datos_no_se_vuelven_a_pedir():
    s = s_con()
    *_, r = charlar(s, "quiero hablar con una persona", "Ana 71234567", "quiero hablar con alguien")
    assert r.estado == "derivada"
    assert RESPONDERA in r.respuesta
    assert "celular" not in r.respuesta
    assert s.interesados.consultas[1]["interesado_id"] == 1


def test_un_tema_ajeno_da_el_contacto_sin_derivar():
    s = servicios(similitud=0.0, interesados=Interesados())  # ningún módulo se parece
    (r,) = charlar(s, "¿hay estacionamiento en la universidad?")
    assert r.estado == "informacion_insuficiente"
    assert fuera_de_alcance(CONTACTO) in r.respuesta
    assert s.interesados.consultas == []


def test_declinar_no_guarda_datos():
    s = s_con()
    _, r = charlar(s, "quiero hablar con una persona", "no, gracias")
    assert r.respuesta.startswith(NO_GUARDADO)
    assert s.interesados.contactos == {}


def test_si_responde_con_otra_pregunta_se_atiende_la_pregunta():
    s = s_con()
    _, r = charlar(s, "quiero hablar con una persona", "¿cuánto cuesta?")
    assert r.temas == ["inversion"]
    assert s.interesados.contactos == {}


def test_si_falta_el_numero_lo_vuelve_a_pedir():
    s = s_con()
    _, r, ultimo = charlar(s, "quiero hablar con una persona", "Ana", "Ana 71234567")
    assert "número de celular" in r.respuesta
    assert ultimo.respuesta.startswith("¡Gracias, Ana!")


# --- Registro de interés ---------------------------------------------------------------------------


def test_avisame_de_la_proxima_version():
    s = s_con()
    r1, r2 = charlar(s, "avísenme cuando se abra la próxima versión", "Ana 71234567")
    assert r1.temas == ["registrar_interes"]
    assert "registrar tu interés en la próxima versión" in r1.respuesta
    assert s.interesados.intereses == [(1, 1, None, "futura")]
    assert r2.respuesta.startswith("¡Gracias, Ana!")


def test_interes_de_alguien_ya_identificado_se_registra_directo():
    s = s_con()
    *_, r = charlar(s, "quiero hablar con una persona", "Ana 71234567", "me interesa la próxima versión")
    assert r.respuesta.startswith("Listo, registré tu interés")
    assert (1, 1, None, "futura") in s.interesados.intereses


# --- WhatsApp: el número ya se conoce -----------------------------------------------------------------


class RegistroWhatsApp(Registro):
    def abrir(self, canal, identificador):
        conversacion = super().abrir(canal, identificador)
        conversacion.canal, conversacion.identificador = "whatsapp", "+59171234567"
        return conversacion


def test_en_whatsapp_solo_pide_el_nombre():
    s = s_con(RegistroWhatsApp())
    r1, r2 = charlar(s, "quiero hablar con una persona", "Ana Pérez")
    assert r1.respuesta.endswith("Si me dejas tu nombre, registro tus datos en la lista de personas interesadas.")
    assert r2.respuesta.startswith("¡Gracias, Ana Pérez! Registré tus datos en la lista de personas interesadas.")
    assert "+59171234567" in s.interesados.contactos
