"""Decisiones del 08/12/2026 sobre el flujo del chat.

- Varias preguntas por mensaje (comas, «cuál/cuáles»), como máximo tres temas.
- Reglas para ubicación, certificado, cierre de inscripciones y titulación.
- La oferta se presenta con el estado de cada programa; los que no tienen las
  inscripciones abiertas solo dan la información básica.
- Una mención dudosa de otro programa vuelve a mostrar la oferta, sin preguntar
  «¿te refieres a…?».
- Pasados diez mensajes, se recomienda la atención humana sin hablar de un límite.
- Titulación: la guía oficial y los contactos exclusivos (datos ficticios aquí).
"""

from dataclasses import replace
from datetime import date

import pytest

from app.aplicacion.chat.interpretacion import segmentos, temas_por_regla
from app.aplicacion.consultas.ficha import (
    describir_cierre_inscripciones,
    describir_general,
    describir_ubicacion,
    menu_programas,
)
from app.aplicacion.consultas.inscripcion import (
    describir_titulacion,
    formatear_telefono_institucional,
)
from app.aplicacion.chat.interpretacion import detectar_perfil
from app.aplicacion.modelos import Adjunto, ContactoInstitucional, ConvocatoriaVigente, DatosTitulacion
from app.dominio.conversacion import LIMITE_MENSAJES
from tests.test_conversacion import CIBER, CONTACTO, DATOS, Catalogo, charlar, ficha, servicios

CERRADO = ConvocatoriaVigente(3, "Diplomado en Robótica de Prueba", 1, "inscripciones_cerradas")

GUIA = Adjunto("Procedimiento de titulación", "guia.pdf", "application/pdf", 1000,
               "http://127.0.0.1:8000/archivos/1")
TITULACION = DatosTitulacion(
    GUIA,
    [
        ContactoInstitucional("Persona Uno", "Registros Académicos", "uno@ejemplo.edu", "+59140000000"),
        ContactoInstitucional("Persona Dos", None, "dos@ejemplo.edu", None),
    ],
)


class CatalogoCompleto(Catalogo):
    """El catálogo de prueba con el contacto general y la titulación."""

    def contacto_general(self):
        return CONTACTO

    def buscar_titulacion(self):
        return TITULACION


def con_catalogo(vigentes):
    s = servicios(vigentes=vigentes)
    catalogo = CatalogoCompleto(list(vigentes))
    return replace(s, oferta=catalogo, inscripcion=catalogo, academico=catalogo)


# --- Interpretación ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("¿Dónde son las clases?", ["ubicacion"]),
        ("¿Dan certificado?", ["certificado"]),
        ("¿Hasta cuándo puedo inscribirme?", ["cierre_inscripciones"]),
        ("¿cuáles son los requisitos para titularme?", ["titulacion"]),
        ("¿cuánto cuesta titularme?", ["titulacion"]),
        ("¿qué requisitos piden?", ["requisitos"]),
        # Una pregunta más concreta absorbe a la general.
        ("¿cuánto cuesta y hay descuento?", ["descuentos"]),
        # Decir el perfil no es preguntar por los docentes.
        ("soy docente de la UCB", []),
    ],
)
def test_reglas_de_temas(texto, esperado):
    assert temas_por_regla(texto) == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Hola, cuánto cuesta, cuáles son los requisitos",
         ["Hola", "cuánto cuesta", "cuáles son los requisitos"]),
        ("cuánto cuesta, cuándo empieza y quiénes son los docentes",
         ["cuánto cuesta", "cuándo empieza", "quiénes son los docentes"]),
    ],
)
def test_las_comas_y_cual_separan_preguntas(texto, esperado):
    assert segmentos(texto) == esperado


# --- Oferta con estados -------------------------------------------------------------------


def test_el_menu_muestra_el_estado_de_cada_programa():
    assert menu_programas([CIBER, CERRADO]) == (
        "1. Diplomado en Ciberseguridad de Desarrollo y Operaciones (5.ª versión) · inscripciones abiertas\n"
        "2. Diplomado en Robótica de Prueba (1.ª versión) · inscripciones cerradas"
    )


def test_que_programas_tienen_lista_la_oferta_sin_elegir_antes():
    s = con_catalogo((CIBER, CERRADO))
    lista, elegido = charlar(s, "¿qué diplomados tienen?", "2")
    assert lista.temas == ["programas"]
    assert "2. Diplomado en Robótica de Prueba (1.ª versión) · inscripciones cerradas" in lista.respuesta
    assert lista.respuesta.endswith("Escribe el número o el nombre del que te interesa.")
    assert elegido.respuesta.startswith(
        "Te cuento sobre el programa Diplomado en Robótica de Prueba (1.ª versión). Estado: inscripciones cerradas."
    )


def test_un_programa_cerrado_solo_da_la_informacion_basica():
    parte = describir_general(ficha(CERRADO))
    assert "Objetivo: Formar profesionales en desarrollo seguro." in parte.texto
    assert "Modalidad" not in parte.texto
    assert "inversión" not in parte.texto.lower()


def test_un_programa_cerrado_no_da_precios_ni_inscripcion():
    s = con_catalogo((CERRADO,))
    (r,) = charlar(s, "¿cuánto cuesta el diplomado de robótica?")
    assert r.estado == "convocatoria_no_disponible"
    assert "no tiene las inscripciones abiertas (estado: inscripciones cerradas)" in r.respuesta
    assert "Bs" not in r.respuesta


# --- Cambio de programa -------------------------------------------------------------------


def test_una_mencion_dudosa_de_otro_programa_vuelve_a_mostrar_la_oferta():
    s = con_catalogo((CIBER, DATOS))
    _, menu, elegido = charlar(
        s, "info del diplomado de ciberseguridad", "¿el diplomado de analítica tiene docentes?", "2"
    )
    assert menu.estado == "aclaracion_requerida"
    assert menu.respuesta.startswith("Estos son nuestros programas de posgrado:\n1. ")
    assert "te refieres" not in menu.respuesta.lower()
    assert elegido.temas == ["docentes"]
    assert s.registro.conversaciones["sesion-de-prueba"].convocatoria_id == 2


def test_una_mencion_clara_de_otro_programa_cambia_sin_preguntar():
    s = con_catalogo((CIBER, DATOS))
    *_, r = charlar(s, "info del diplomado de ciberseguridad", "¿y el diplomado en analítica de datos cuánto cuesta?")
    assert r.respuesta.startswith("Ahora te ayudo con el programa Diplomado en Analítica de Datos (2.ª versión).")


# --- Límite de mensajes -------------------------------------------------------------------


def test_pasados_diez_mensajes_se_recomienda_hablar_con_una_persona():
    s = con_catalogo((CIBER,))
    respuestas = charlar(s, *["¿cuándo empieza?"] * (LIMITE_MENSAJES + 1))
    assert all(r.temas == ["fechas"] for r in respuestas[:LIMITE_MENSAJES])
    ultima = respuestas[-1]
    assert ultima.temas == ["limite_mensajes"]
    assert ultima.estado == "derivada"
    assert ultima.respuesta == (
        "Para seguir resolviendo tus dudas, te recomiendo hablar directamente con Yanina Galaburda "
        "(responsable de la carrera de Ingeniería de Sistemas), que puede atenderte personalmente."
    )
    for palabra in ("límite", "limite", "máximo", "maximo"):
        assert palabra not in ultima.respuesta.lower()


def test_sin_programa_elegido_el_limite_usa_el_contacto_general():
    s = con_catalogo((CIBER, DATOS))
    *_, ultima = charlar(s, *["hola"] * (LIMITE_MENSAJES + 1))
    assert ultima.temas == ["limite_mensajes"]
    assert "Yanina Galaburda" in ultima.respuesta


# --- Ubicación, cierre y titulación ---------------------------------------------------------


def test_ubicacion_presencial_incluye_la_sede():
    presencial = replace(ficha(CIBER), modalidad="presencial", sede="Campus de prueba")
    assert describir_ubicacion(presencial).texto.endswith("\nSede: Campus de prueba.")
    assert "Sede" not in describir_ubicacion(ficha(CIBER)).texto  # virtual


def test_hasta_cuando_me_inscribo_da_el_inicio():
    assert describir_cierre_inscripciones(ficha(CIBER)).texto == (
        "Las inscripciones están abiertas y el programa inicia el 24/11/2026."
    )
    sin_fecha = replace(ficha(CIBER), fecha_inicio=None)
    assert describir_cierre_inscripciones(sin_fecha).texto == "Las inscripciones están abiertas."


def test_telefono_institucional_sin_interno():
    # Migración 24: el interno telefónico es de uso administrativo y no se publica.
    assert formatear_telefono_institucional(TITULACION.contactos[0]) == "0000000"
    assert formatear_telefono_institucional(TITULACION.contactos[1]) is None
    contacto = ContactoInstitucional("X", None, None, "+59144000000")
    assert formatear_telefono_institucional(contacto) == "4000000"


def test_la_titulacion_envia_la_guia_como_archivo_y_los_contactos():
    parte = describir_titulacion(TITULACION, CONTACTO)
    texto = parte.texto
    assert parte.adjuntos == (GUIA,)
    assert texto.startswith(
        "Te envío la guía «Procedimiento de titulación», con el procedimiento del trámite de titulación."
    )
    assert "http" not in texto  # la guía va como archivo, no como enlace en el texto
    assert "Para consultas sobre el trámite de titulación:\n" in texto
    assert "• Persona Uno, Registros Académicos: correo uno@ejemplo.edu · tel. 0000000" in texto
    assert "• Persona Dos: dos@ejemplo.edu" in texto


def test_sin_guia_ni_contactos_se_pasa_el_contacto_del_programa():
    parte = describir_titulacion(DatosTitulacion(None, []), CONTACTO)
    assert parte.estado == "informacion_insuficiente"
    assert "Yanina Galaburda" in parte.texto


@pytest.mark.parametrize(
    "texto",
    [
        "¿qué documentos necesito para titularme?",
        "¿Cómo me titulo?",
        "hola, ¿cómo es la titulación del diplomado de ciberseguridad?",
        "¿cómo hago el trámite de titulación?",
    ],
)
def test_el_tramite_de_titulacion_se_responde_con_la_guia(texto):
    s = con_catalogo((CIBER,))
    (r,) = charlar(s, texto)
    assert r.temas == ["titulacion"]
    assert r.adjuntos == (GUIA,)
    assert "Titulación vía diplomado" not in r.respuesta


@pytest.mark.parametrize(
    "texto",
    [
        "quiero titularme con el diplomado",
        "¿cómo me titulo con el diplomado de ciberseguridad?",
        "titulación vía diplomado",
        "es por titulación",
    ],
)
def test_titularse_via_diplomado_es_el_perfil_de_inscripcion(texto):
    assert detectar_perfil(texto) == "titulacion_diplomado"
    assert "titulacion" not in temas_por_regla(texto)


@pytest.mark.parametrize("texto", ["¿cómo me titulo?", "¿cómo es la titulación del diplomado?"])
def test_el_tramite_no_es_el_perfil(texto):
    assert detectar_perfil(texto) is None


def test_los_pasos_de_titulacion_via_diplomado_no_llevan_la_guia():
    s = con_catalogo((CIBER,))
    (r,) = charlar(s, "quiero titularme con el diplomado")
    assert r.temas == ["inscripcion"]
    assert "con el perfil «Titulación vía diplomado»" in r.respuesta
    assert r.adjuntos == ()
    assert "Te envío la guía" not in r.respuesta


# --- Horario y lista de programas --------------------------------------------------------------


def test_el_horario_se_responde_directo():
    con_horario = replace(ficha(CIBER), horario_general="Lunes y miércoles de 19:00 a 22:00")

    class ConHorario(CatalogoCompleto):
        def buscar_ficha(self, convocatoria_id):
            return con_horario

    catalogo = ConHorario([CIBER, DATOS])
    s = replace(servicios(vigentes=(CIBER, DATOS)), oferta=catalogo, inscripcion=catalogo, academico=catalogo)
    (r,) = charlar(s, "Hola quiero saber el horario del diplomado de Ciberseguridad?")
    assert r.temas == ["horario"]
    assert r.respuesta.startswith("¡Hola! Horario: Lunes y miércoles de 19:00 a 22:00")


def test_sin_horario_registrado_da_la_modalidad():
    (r,) = charlar(con_catalogo((CIBER,)), "¿a qué hora son las clases?")
    assert r.temas == ["horario"]
    assert r.respuesta.startswith("La modalidad es virtual.")


@pytest.mark.parametrize("texto", ["hola", "buenas tardes", "quiero información", "¿cuánto cuesta?", "asdf"])
def test_cualquier_mensaje_sin_programa_recibe_la_lista(texto):
    (r,) = charlar(con_catalogo((CIBER, DATOS)), texto)
    assert r.estado == "aclaracion_requerida"
    assert "Estos son nuestros programas de posgrado:\n1. " in r.respuesta
    assert r.respuesta.endswith("¿Sobre cuál quieres información? Escribe su número o su nombre.")


def test_pedir_una_persona_sin_programa_dice_para_que_se_pregunta():
    s = con_catalogo((CIBER, DATOS))
    menu, contacto = charlar(s, "quiero hablar con una persona", "1")
    assert menu.respuesta.startswith(
        "¿Sobre qué programa es tu consulta? Así te paso el contacto de quien lo atiende.\n1. "
    )
    assert contacto.temas == ["atencion_humana"]
    assert contacto.respuesta.startswith("Puedes comunicarte con Yanina Galaburda")


# --- Programa nombrado junto con otra pregunta -----------------------------------------------


def test_nombrar_el_programa_y_preguntar_un_contenido_busca_en_los_modulos():
    s = servicios(vigentes=(CIBER, DATOS), similitud=0.9)
    (r,) = charlar(s, "¿En el diplomado de ciberseguridad se estudia malware?")
    assert r.temas == ["contenido"]
    assert s.generador.llamado
    assert not r.respuesta.startswith("Te cuento sobre")


def test_nombrar_el_programa_y_preguntar_algo_que_no_esta_es_fuera_de_alcance():
    s = servicios(vigentes=(CIBER, DATOS), similitud=0.1)
    (r,) = charlar(s, "¿En el diplomado de ciberseguridad veremos redes neuronales?")
    assert r.temas == ["contenido"]
    assert r.respuesta.startswith("Esa información está fuera de mi alcance. Puedes consultarla con Yanina")


@pytest.mark.parametrize(
    "texto",
    ["dame detalles del diplomado de ciberseguridad", "necesito información general del diplomado de ciberseguridad"],
)
def test_pedir_detalles_del_programa_da_la_informacion_general(texto):
    s = servicios(vigentes=(CIBER, DATOS), similitud=0.1)
    (r,) = charlar(s, texto)
    assert r.temas == ["informacion_general"]
    assert r.respuesta.startswith("Te cuento sobre el programa Diplomado en Ciberseguridad")


def test_presentar_el_interes_y_preguntar_algo_concreto_responde_solo_eso():
    (r,) = charlar(con_catalogo((CIBER, DATOS)),
                   "hola, me interesa el diplomado de ciberseguridad. ¿cuánto cuesta?")
    assert r.temas == ["inversion"]
    assert "Te cuento sobre" not in r.respuesta
