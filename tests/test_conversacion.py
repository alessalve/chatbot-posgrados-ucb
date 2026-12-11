"""Pruebas del flujo de conversación con dobles en memoria.

El clasificador falso reconoce temas por palabras clave, así estas pruebas cubren
las decisiones del flujo (convocatoria, perfil, temas, formato) sin Ollama. La
calidad de la detección real se mide con evaluacion/evaluar_conversacion.py.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.aplicacion.chat.atencion import SIN_CONVOCATORIAS, ServiciosChat, atender_mensaje
from app.aplicacion.chat.interpretacion import (
    detectar_perfil,
    detectar_programas,
    numero_de_opcion,
    segmentos,
    sin_tildes,
)
from app.aplicacion.consultas.contacto import fuera_de_alcance
from app.dominio.contacto import Contacto
from app.aplicacion.consultas.ficha import (
    describir_cuenta,
    describir_duracion_tema,
    describir_fechas,
    describir_general,
    describir_inversion,
    describir_modalidad,
    describir_objetivo,
    describir_perfil_egreso,
    describir_plan,
)
from app.aplicacion.modelos import (
    Candidato,
    ConvocatoriaVigente,
    CuentaBancaria,
    DatosInscripcion,
    Descuento,
    FichaConvocatoria,
    ModuloResumen,
    PlanDetalle,
    PlanResumen,
)
from app.aplicacion.respuestas import CIERRE
from app.dominio.academico import DatosModulo, RedaccionAcademica
from app.dominio.conversacion import Conversacion
from app.dominio.inscripcion import PasoProcedimiento, PerfilPostulante

CIBER = ConvocatoriaVigente(1, "Diplomado en Ciberseguridad de Desarrollo y Operaciones", 5, "inscripciones_abiertas")
DATOS = ConvocatoriaVigente(2, "Diplomado en Analítica de Datos", 2, "inscripciones_abiertas")

PERFILES = [
    PerfilPostulante("titulacion_diplomado", "Titulación vía diplomado"),
    PerfilPostulante("alumni", "Alumni UCB"),
    PerfilPostulante("externo", "Profesional externo"),
    PerfilPostulante("corporativo", "Grupo corporativo"),
]

REGULAR = PlanDetalle("Regular", Decimal("4300.00"), Decimal("1000.00"), 4, Decimal("825.00"), "BOB", True)
# El pago al contado es un descuento que se informa tal cual (migración 20).
# Sin perfil: vale para todos (migración 24).
CONTADO = Descuento("Pago al contado", None, None, Decimal("8.00"),
                    "El pago debe ser realizado antes del primer día de clases.")
CUENTA = CuentaBancaria("Banco Ejemplo", "Corriente", "0000000", "Universidad de prueba", "123")


CONTACTO = Contacto("Yanina Galaburda", "responsable de la carrera de Ingeniería de Sistemas")


def ficha(convocatoria: ConvocatoriaVigente) -> FichaConvocatoria:
    return FichaConvocatoria(
        convocatoria_id=convocatoria.id,
        programa=convocatoria.programa,
        numero_version=convocatoria.numero_version,
        estado_oferta=convocatoria.estado_oferta,
        objetivo="Formar profesionales en desarrollo seguro.\n\nObjetivos específicos:\n1. Uno.",
        perfil_egreso="Integra la seguridad en el ciclo de vida del software.",
        modalidad="virtual",
        descripcion_modalidad="Las actividades se realizan en línea.",
        fecha_inicio=date(2026, 11, 24),
        fecha_fin=date(2027, 6, 9),
        horario_general=None,
        modulos=[
            ModuloResumen(1, "Fundamentos", "modulo", ["Docente Uno"]),
            ModuloResumen(2, "Trabajo final", "trabajo_final", []),
        ],
        planes=[REGULAR],
        cuentas=[CUENTA],
        descuentos=[CONTADO],
        contacto=CONTACTO,
    )


PASOS = [PasoProcedimiento(2, "Completa el formulario: {formulario}")]
PASOS_TITULACION = [PasoProcedimiento(1, "Agenda la cita de titulación.")]


class Registro:
    def __init__(self):
        self.conversaciones: dict[str, Conversacion] = {}
        self.mensajes: list[dict] = []

    def abrir(self, canal, identificador):
        if identificador not in self.conversaciones:
            self.conversaciones[identificador] = Conversacion(len(self.conversaciones) + 1)
        actual = self.conversaciones[identificador]
        return replace(actual, temas_pendientes=list(actual.temas_pendientes))

    def actualizar(self, conversacion):
        identificador = next(k for k, v in self.conversaciones.items() if v.id == conversacion.id)
        self.conversaciones[identificador] = conversacion

    def guardar_mensaje(self, conversacion_id, direccion, texto, **datos):
        self.mensajes.append({"conversacion_id": conversacion_id, "direccion": direccion, "texto": texto, **datos})
        return len(self.mensajes)


class Catalogo:
    def __init__(self, vigentes):
        self.vigentes = vigentes
        self.desactivados: set[str] = set()  # perfiles desactivados en el panel

    def perfiles_activos(self):
        return {"titulacion_diplomado", "alumni", "externo", "corporativo", "personal_ucb"} - self.desactivados

    def listar_vigentes(self):
        return self.vigentes

    def listar_perfiles(self, convocatoria_id):
        return [p for p in PERFILES if p.codigo not in self.desactivados]

    def buscar_ficha(self, convocatoria_id):
        return next((ficha(v) for v in self.vigentes if v.id == convocatoria_id), None)

    def buscar_inscripcion(self, convocatoria_id):
        return DatosInscripcion(
            estado_oferta="inscripciones_abiertas",
            perfiles=self.listar_perfiles(convocatoria_id),
            pasos=PASOS,
            pasos_titulacion=PASOS_TITULACION,
            planes=[PlanResumen("Regular", Decimal("1000.00"), "BOB")],
            formulario="https://formulario.ejemplo/",
            carrera="Sistemas",
            director="Directora",
            responsable="Responsable",
            coordinador="Coordinador",
            coordinador_telefono=None,
        )

    def estado_convocatoria(self, convocatoria_id):
        return "inscripciones_abiertas"

    def listar_modulos(self, convocatoria_id):
        return [DatosModulo(1, "Fundamentos", "modulo", "Introduce el desarrollo seguro del software.")]

    def buscar_modulo(self, convocatoria_id, orden):
        return None


PALABRAS_CLAVE = {
    "saludo": ["hola", "buen dia"],
    "despedida": ["gracias"],
    "informacion_general": ["informacion"],
    "fechas": ["empieza", "inicia"],
    "inversion": ["cuesta", "precio"],
    "medios_pago": ["cuenta"],
    "inscripcion": ["inscribo", "inscribirme"],
    "docentes": ["docentes"],
}


class Clasificador:
    def puntuar(self, texto):
        normalizado = sin_tildes(texto)
        return {
            tema: 0.9
            for tema, claves in PALABRAS_CLAVE.items()
            if any(clave in normalizado for clave in claves)
        }


class Buscador:
    def __init__(self, similitud=0.1):
        self.similitud = similitud

    def ordenar(self, pregunta, modulos):
        return [Candidato(m, self.similitud) for m in modulos]


class Generador:
    def __init__(self):
        self.llamado = False

    def redactar(self, pregunta, fichas):
        self.llamado = True
        return RedaccionAcademica(True, 1, "el desarrollo seguro del software", "Sí, verás desarrollo seguro.")


class Interesados:
    """Doble en memoria de RegistroInteresados: guarda lo que se registraría."""

    def __init__(self):
        self.contactos: dict[str, dict] = {}
        self.intereses: list[tuple] = []

    def guardar_contacto(self, nombres, telefono, canal):
        contacto = self.contactos.setdefault(telefono, {"id": len(self.contactos) + 1})
        contacto.update(nombres=nombres, canal=canal)
        return contacto["id"]

    def registrar_interes(self, interesado_id, convocatoria_id, perfil, momento):
        self.intereses.append((interesado_id, convocatoria_id, perfil, momento))


def servicios(vigentes=(CIBER,), similitud=0.1, generador=None, registro=None, interesados=None):
    catalogo = Catalogo(list(vigentes))
    return ServiciosChat(
        registro=registro or Registro(),
        oferta=catalogo,
        inscripcion=catalogo,
        academico=catalogo,
        clasificador=Clasificador(),
        buscador=Buscador(similitud),
        generador=generador or Generador(),
        interesados=interesados or Interesados(),
        umbral_tema=0.7,
        umbral_similitud=0.2,
        maximo_fichas=3,
    )


def charlar(s, *mensajes, sesion="sesion-de-prueba"):
    return [atender_mensaje(s, "web", sesion, m) for m in mensajes]


# --- Convocatoria ------------------------------------------------------------------


def test_primer_mensaje_con_el_nombre_del_programa_da_informacion_general():
    (r,) = charlar(servicios(), "Buen día, me puede dar información sobre el diplomado de ciberseguridad de desarrollo y operaciones")
    assert r.estado == "respondida"
    assert r.temas == ["informacion_general"]
    # «Buen día» es un saludo: la respuesta empieza saludando.
    assert r.respuesta.startswith(
        "¡Hola! Te cuento sobre el programa Diplomado en Ciberseguridad de Desarrollo y Operaciones (5.ª versión)."
    )
    assert "Contenido académico:\n1. Fundamentos\n2. Trabajo final" in r.respuesta
    assert "Regular: Bs 4.300,00 en total" in r.respuesta
    assert r.respuesta.endswith(CIERRE)


def test_hola_con_una_sola_convocatoria_la_presenta():
    (r,) = charlar(servicios(), "hola")
    assert r.respuesta.startswith(
        "¡Hola! Actualmente tenemos abierta la inscripción del programa Diplomado en "
        "Ciberseguridad de Desarrollo y Operaciones (5.ª versión)."
    )
    # Todavía no preguntó nada: no corresponde «¿Tienes otra duda…?».
    assert r.respuesta.endswith("¿En qué puedo ayudarte?")
    assert CIERRE not in r.respuesta


def test_varias_convocatorias_se_pregunta_y_se_elige_por_numero():
    s = servicios(vigentes=(CIBER, DATOS))
    menu, elegida = charlar(s, "hola", "2")
    assert menu.estado == "aclaracion_requerida"
    assert menu.respuesta.startswith(
        "¡Hola! Estos son nuestros programas de posgrado:\n"
        "1. Diplomado en Ciberseguridad de Desarrollo y Operaciones (5.ª versión) · inscripciones abiertas\n"
        "2. Diplomado en Analítica de Datos (2.ª versión) · inscripciones abiertas\n\n"
    )
    assert menu.respuesta.endswith("¿Sobre cuál quieres información? Escribe su número o su nombre.")
    assert "Analítica de Datos" in elegida.respuesta


def test_la_consulta_hecha_antes_de_elegir_se_responde_despues():
    s = servicios(vigentes=(CIBER, DATOS))
    menu, respuesta = charlar(s, "¿Cuánto cuesta?", "1")
    assert menu.estado == "aclaracion_requerida"
    assert respuesta.temas == ["inversion"]
    assert respuesta.respuesta.startswith("La inversión tiene estos planes:")


def test_la_convocatoria_elegida_se_recuerda():
    s = servicios(vigentes=(CIBER, DATOS))
    *_, r = charlar(s, "info del diplomado de analítica de datos", "¿cuándo empieza?")
    assert r.temas == ["fechas"]
    assert s.registro.conversaciones["sesion-de-prueba"].convocatoria_id == 2


def test_nombrar_otro_programa_cambia_la_convocatoria():
    s = servicios(vigentes=(CIBER, DATOS))
    *_, r = charlar(s, "info del diplomado de ciberseguridad", "¿y el diplomado de analítica de datos cuánto cuesta?")
    assert r.respuesta.startswith("Ahora te ayudo con el programa Diplomado en Analítica de Datos (2.ª versión).")


def test_sin_convocatorias_vigentes():
    (r,) = charlar(servicios(vigentes=()), "hola")
    assert SIN_CONVOCATORIAS in r.respuesta


# --- Temas ---------------------------------------------------------------------------


def test_dos_preguntas_en_un_mensaje_se_responden_juntas():
    (r,) = charlar(servicios(), "¿Cuánto cuesta y cuándo empieza?")
    assert r.temas == ["inversion", "fechas"]
    assert "¡Claro!" not in r.respuesta
    assert r.respuesta.count(CIERRE) == 1
    assert r.respuesta.index("La inversión") < r.respuesta.index("El programa inicia")


def test_como_maximo_tres_temas_por_mensaje():
    (r,) = charlar(
        servicios(),
        "¿Cuánto cuesta? ¿Cuándo empieza? ¿Quiénes son los docentes? ¿Cuáles son los requisitos?",
    )
    assert r.temas == ["inversion", "fechas", "docentes"]
    assert "requisitos" not in r.respuesta.lower()


def test_saludo_con_pregunta_empieza_con_hola():
    (r,) = charlar(servicios(), "Hola, ¿cuándo empieza?")
    assert r.respuesta.startswith("¡Hola! El programa inicia el 24/11/2026")
    assert "¡Claro!" not in r.respuesta


def test_despedida_no_pregunta_por_otra_duda():
    (r,) = charlar(servicios(), "muchas gracias")
    assert r.respuesta.startswith("¡Gracias por escribirnos!")
    assert CIERRE not in r.respuesta


def test_mensaje_sin_tema_reconocido_se_busca_en_los_modulos():
    generador = Generador()
    # «pentesting» no está escrito en la descripción: no hay coincidencia literal y se usa el RAG.
    (r,) = charlar(servicios(similitud=0.5, generador=generador), "veremos pentesting?")
    assert generador.llamado
    assert r.temas == ["contenido"]
    assert "Esto se aborda en el módulo 1, «Fundamentos»" in r.respuesta


def test_mensaje_fuera_de_alcance_no_llama_al_modelo():
    generador = Generador()
    (r,) = charlar(servicios(similitud=0.05, generador=generador), "recetas de cocina")
    assert not generador.llamado
    assert fuera_de_alcance(CONTACTO) in r.respuesta
    assert "Yanina Galaburda (responsable de la carrera de Ingeniería de Sistemas)" in r.respuesta


# --- Perfil -----------------------------------------------------------------------------


def test_inscripcion_sin_perfil_pregunta_y_retoma():
    s = servicios()
    menu, pasos = charlar(s, "¿Cómo me inscribo?", "1")
    assert menu.estado == "aclaracion_requerida"
    assert menu.respuesta.startswith("Para indicarte los pasos, ¿cómo te vas a inscribir?")
    assert "1. Titulación vía diplomado" in menu.respuesta
    assert pasos.temas == ["inscripcion"]
    assert "1. Agenda la cita de titulación." in pasos.respuesta


def test_perfil_dicho_en_el_mensaje_no_se_pregunta():
    (r,) = charlar(servicios(), "Soy egresado de la UCB, ¿cómo me inscribo?")
    assert r.estado == "respondida"
    assert "«Alumni UCB»" in r.respuesta
    assert "titulación" not in r.respuesta


def test_un_perfil_desactivado_no_se_reconoce_aunque_se_escriba():
    # Etapa 5 del panel: desactivado, el chat no lo guarda y pregunta con la lista vigente.
    s = servicios()
    s.inscripcion.desactivados.add("alumni")
    r, _ = charlar(s, "Soy egresado de la UCB, ¿cómo me inscribo?", "Soy egresado")
    assert r.estado == "aclaracion_requerida"
    assert r.respuesta.startswith("Para indicarte los pasos, ¿cómo te vas a inscribir?")
    assert "Alumni UCB" not in r.respuesta and "Profesional externo" in r.respuesta
    assert s.registro.conversaciones["sesion-de-prueba"].perfil is None


def test_otra_pregunta_en_lugar_del_perfil_se_atiende():
    s = servicios()
    _, r = charlar(s, "¿Cómo me inscribo?", "¿cuándo empieza?")
    assert r.temas == ["fechas"]
    assert s.registro.conversaciones["sesion-de-prueba"].pendiente is None


# --- Registro -----------------------------------------------------------------------------


def test_se_guardan_el_mensaje_y_la_respuesta():
    s = servicios()
    (r,) = charlar(s, "¿cuánto cuesta?")
    entrante, saliente = s.registro.mensajes
    assert entrante["direccion"] == "entrante" and entrante["texto"] == "¿cuánto cuesta?"
    assert saliente["direccion"] == "saliente"
    assert saliente["temas"] == ["inversion"]
    assert saliente["estado_respuesta"] == "respondida"
    assert saliente["duracion_ms"] >= 0
    assert r.mensaje_id == 2


# --- Interpretación del texto ---------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Buen día, info del diplomado de ciberseguridad", [1]),
        ("ciberseguridad de desarrollo y operaciones", [1]),  # dos palabras distintivas
        ("quiero saber de desarrollo seguro", []),  # una palabra y sin «diplomado»
        ("diplomado de seguridad", []),
        ("¿hay un diplomado?", []),
    ],
)
def test_detectar_programas(texto, esperado):
    assert [c.id for c in detectar_programas(texto, [CIBER, DATOS])] == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Soy egresado de la UCB", "alumni"),
        ("soy egresada de otra universidad", "externo"),
        ("me quiero titular con el diplomado", "titulacion_diplomado"),
        ("es por titulación", "titulacion_diplomado"),
        ("somos varios de la misma empresa", "corporativo"),
        ("necesito mi título?", None),
        ("¿cuánto cuesta?", None),
    ],
)
def test_detectar_perfil(texto, esperado):
    assert detectar_perfil(texto) == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("¿Cuánto cuesta y cuándo empieza?", ["Cuánto cuesta", "cuándo empieza"]),
        ("ciberseguridad de desarrollo y operaciones", ["ciberseguridad de desarrollo y operaciones"]),
        ("Hola. ¿Cómo me inscribo?", ["Hola", "Cómo me inscribo"]),
        ("¿?", []),
    ],
)
def test_segmentos(texto, esperado):
    assert segmentos(texto) == esperado


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [("2", 2), (" 1. ", 1), ("opción 3", 3), ("la 1", 1), ("2 personas", None), ("hola", None)],
)
def test_numero_de_opcion(texto, esperado):
    assert numero_de_opcion(texto) == esperado


# --- Textos de información general -----------------------------------------------------


def test_describir_planes():
    assert describir_plan(REGULAR) == (
        "Regular: Bs 4.300,00 en total, con un pago inicial de Bs 1.000,00 y 4 cuotas de Bs 825,00."
    )
    # Sin plan calculado al contado: el descuento se informa con su porcentaje.
    assert describir_inversion(ficha(CIBER)).texto == (
        "La inversión tiene estos planes:\n"
        "• Regular: Bs 4.300,00 en total, con un pago inicial de Bs 1.000,00 y 4 cuotas de Bs 825,00.\n"
        "• Pago al contado: 8 % de descuento, para todos los perfiles. "
        "El pago debe ser realizado antes del primer día de clases.\n"
        "El pago inicial del plan que elijas es un requisito para la inscripción."
    )


def test_las_fechas_con_el_prefijo_general():
    assert describir_fechas(ficha(CIBER)).texto == (
        "El programa inicia el 24/11/2026 y su conclusión está programada para el 09/06/2027."
    )


@pytest.mark.parametrize(
    ("duracion", "horas", "esperado"),
    [
        ("6 meses", 880, "Dura 6 meses (880 horas académicas)."),
        ("8 semestres", None, "Dura 8 semestres."),
        ("18 meses, sin incluir la elaboración de la tesis", None,
         "Dura 18 meses, sin incluir la elaboración de la tesis."),
    ],
)
def test_la_duracion_se_responde_tal_como_se_publica(duracion, horas, esperado):
    # Sin fecha de inicio, la duración se responde igual (decisión del 09/12/2026).
    datos = replace(ficha(CIBER), fecha_inicio=None, fecha_fin=None, duracion=duracion, horas_academicas=horas)
    assert describir_duracion_tema(datos).texto == esperado
    assert esperado in describir_general(datos).texto


def test_objetivo_y_perfil_de_egreso():
    datos = ficha(CIBER)
    assert describir_objetivo(datos).texto == (
        "Objetivo del programa Diplomado en Ciberseguridad de Desarrollo y Operaciones (5.ª versión):\n"
        "Formar profesionales en desarrollo seguro.\n\nObjetivos específicos:\n1. Uno."
    )
    assert describir_perfil_egreso(datos).estado == "respondida"
    assert describir_objetivo(replace(datos, objetivo=None)).estado == "informacion_insuficiente"


def test_la_informacion_general_muestra_solo_el_objetivo_general():
    texto = describir_general(ficha(CIBER)).texto
    assert "Objetivo: Formar profesionales en desarrollo seguro." in texto
    assert "Objetivos específicos" not in texto


def test_describir_cuenta():
    assert describir_cuenta(CUENTA) == (
        "Depósito o transferencia a la cuenta corriente N.º 0000000 del Banco Ejemplo, "
        "a nombre de Universidad de prueba (NIT 123)."
    )


def test_modalidad_sin_horario_da_lo_que_hay_sin_avisos():
    parte = describir_modalidad(ficha(CIBER))
    assert parte.texto == "La modalidad es virtual. Las actividades se realizan en línea."


class ClasificadorQueAdivinaContenido:
    """Como los embeddings reales con «diplomado de ciberseguridad»: adivinan un tema."""

    def puntuar(self, texto):
        return {"contenido": 0.9}


def test_un_mensaje_que_solo_nombra_el_programa_da_la_informacion_general():
    s = replace(servicios(vigentes=(CIBER, DATOS)), clasificador=ClasificadorQueAdivinaContenido())
    (r,) = charlar(s, "diplomado de ciberseguridad")
    assert r.temas == ["informacion_general"]
    assert "fuera de mi alcance" not in r.respuesta
    (r,) = charlar(s, "info del diplomado en analítica de datos", sesion="otra-sesion")
    assert r.temas == ["informacion_general"]
