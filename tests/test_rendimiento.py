"""Pruebas de los mecanismos de rendimiento y concurrencia (29/11/2026).

- Índice invertido: responde sin Qwen cuando la pregunta usa las palabras de la malla.
- Turnos: conversaciones distintas en paralelo; una misma conversación en orden.
- Fila de generación de Qwen y respuesta parcial cuando Ollama no responde.
"""

import threading
import time
from dataclasses import replace

import pytest
from fastapi import HTTPException

from app.adaptadores.entrada.http.errores import servicios_disponibles
from app.adaptadores.salida.ollama.generador import OllamaAcademico
from app.aplicacion.chat.atencion import CONTENIDOS_NO_DISPONIBLES
from app.aplicacion.chat.turnos import Turnos
from app.aplicacion.consultas.academica import resolver_consulta_academica
from app.aplicacion.consultas.indice_modulos import IndiceModulos
from app.aplicacion.errores import ChatOcupado, GeneracionNoDisponible
from app.dominio.academico import DatosModulo
from tests.test_conversacion import charlar, servicios

MODULOS_V5 = [
    DatosModulo(1, "Fundamentos de Seguridad en el Ciclo de Desarrollo de Software", "modulo",
                "Introduce la gestión de riesgos y las prácticas de desarrollo seguro a lo largo "
                "del ciclo de vida del software."),
    DatosModulo(2, "Pruebas de Penetración", "modulo",
                "Aborda la evaluación de seguridad en entornos autorizados y la comunicación de "
                "hallazgos para su corrección."),
    DatosModulo(3, "Código Malicioso y Contramedidas", "modulo",
                "Estudia la identificación de amenazas, las contramedidas y la respuesta a incidentes."),
    DatosModulo(4, "Seguridad en Aplicaciones Web", "modulo",
                "Aborda el desarrollo seguro de aplicaciones web y la prevención de vulnerabilidades comunes."),
    DatosModulo(5, "Seguridad en Desarrollo y Operaciones", "modulo",
                "Explica cómo integrar controles de seguridad y automatizar verificaciones durante el "
                "desarrollo, el despliegue y la operación."),
    DatosModulo(6, "Trabajo final", "trabajo_final",
                "Integra lo aprendido en el diplomado mediante una monografía."),
]

# --- Índice invertido ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("pregunta", "modulos"),
    [
        ("¿veremos gestión de riesgos?", [1]),
        ("¿se estudia la respuesta a incidentes?", [3]),  # singular/plural: incidente(s)
        ("hay que hacer una monografia?", [6]),  # sin tilde
        ("¿qué módulo trata las pruebas de penetración?", [2]),
        ("automatizar verificaciones en el despliegue", [5]),
        ("¿veremos desarrollo seguro?", [1, 4]),  # aparece en dos módulos
        # Sin coincidencia literal: siguen al RAG y decide Qwen.
        ("¿veremos seguridad?", []),  # en todos los módulos: demasiado general
        ("¿veremos desarrollo seguro en Python?", []),  # «python» no está escrito
        ("¿veremos gestión de proyectos?", []),  # «proyectos» no está escrito
        ("¿Se estudia malware?", []),  # paráfrasis: la resuelven los embeddings
        ("veremos inyeccion sql y xss?", []),
        ("¿la monografía es individual?", []),
    ],
)
def test_indice_exige_todas_las_palabras_de_contenido(pregunta, modulos):
    assert [m.orden for m in IndiceModulos(MODULOS_V5).buscar(pregunta)] == modulos


class CatalogoV5:
    def estado_convocatoria(self, convocatoria_id):
        return "inscripciones_abiertas"

    def listar_modulos(self, convocatoria_id):
        return MODULOS_V5

    def buscar_modulo(self, convocatoria_id, orden):
        return None


class NoDebeLlamarse:
    def ordenar(self, *args):
        raise AssertionError("no debía usarse el buscador")

    def redactar(self, *args):
        raise AssertionError("no debía usarse Qwen")


def test_coincidencia_literal_no_usa_embeddings_ni_qwen():
    parte = resolver_consulta_academica(
        CatalogoV5(), NoDebeLlamarse(), 1, None, "¿veremos gestión de riesgos?",
        buscador=NoDebeLlamarse(), umbral_similitud=0.2, maximo_fichas=3,
    )
    assert parte.estado == "respondida"
    assert parte.texto == (
        "Esto se aborda en el módulo 1, «Fundamentos de Seguridad en el Ciclo de Desarrollo de "
        "Software». Introduce la gestión de riesgos y las prácticas de desarrollo seguro a lo "
        "largo del ciclo de vida del software."
    )


def test_coincidencia_en_dos_modulos_los_lista():
    parte = resolver_consulta_academica(
        CatalogoV5(), NoDebeLlamarse(), 1, None, "¿veremos desarrollo seguro?",
        buscador=NoDebeLlamarse(), umbral_similitud=0.2, maximo_fichas=3,
    )
    assert parte.texto.startswith("Esto se aborda en estas partes del programa:\n• Módulo 1, «Fundamentos")
    assert "• Módulo 4, «Seguridad en Aplicaciones Web»" in parte.texto


# --- Turnos ---------------------------------------------------------------------------------


def en_paralelo(*funciones):
    hilos = [threading.Thread(target=f) for f in funciones]
    for h in hilos:
        h.start()
        time.sleep(0.02)  # fija el orden de llegada
    for h in hilos:
        h.join()


def test_conversaciones_distintas_se_atienden_a_la_vez():
    turnos = Turnos(maximo_simultaneos=5, espera_maxima=5)
    dentro = []
    juntas = threading.Barrier(5, timeout=2)  # solo pasa si las 5 están dentro a la vez

    def atender(numero):
        def f():
            with turnos.turno(f"whatsapp:numero-de-prueba-{numero}"):
                dentro.append(numero)
                juntas.wait()
        return f

    en_paralelo(*(atender(n) for n in range(5)))
    assert sorted(dentro) == [0, 1, 2, 3, 4]


def test_una_conversacion_atiende_sus_mensajes_en_orden():
    turnos = Turnos(maximo_simultaneos=5, espera_maxima=5)
    eventos = []

    def mensaje(n):
        def f():
            with turnos.turno("whatsapp:numero-de-prueba"):
                eventos.append(f"inicia {n}")
                time.sleep(0.1)
                eventos.append(f"termina {n}")
        return f

    en_paralelo(mensaje(1), mensaje(2), mensaje(3))
    # Ninguno empieza antes de que termine el anterior, y antes se rechazaban con 429.
    assert eventos == ["inicia 1", "termina 1", "inicia 2", "termina 2", "inicia 3", "termina 3"]
    assert turnos.en_espera() == 0  # no quedan conversaciones registradas


def test_con_el_maximo_ocupado_se_espera_en_lugar_de_rechazar():
    turnos = Turnos(maximo_simultaneos=1, espera_maxima=5)
    eventos = []

    def mensaje(conversacion):
        def f():
            with turnos.turno(conversacion):
                eventos.append(conversacion)
                time.sleep(0.1)
        return f

    en_paralelo(mensaje("web:a"), mensaje("web:b"))
    assert eventos == ["web:a", "web:b"]


def test_si_la_espera_supera_el_maximo_se_rechaza():
    turnos = Turnos(maximo_simultaneos=1, espera_maxima=0.1)
    errores = []

    def lento():
        with turnos.turno("web:a"):
            time.sleep(0.4)

    def apurado():
        try:
            with turnos.turno("web:b"):
                pass
        except ChatOcupado as error:
            errores.append(error)

    en_paralelo(lento, apurado)
    assert len(errores) == 1


def test_chat_ocupado_se_traduce_a_429():
    with pytest.raises(HTTPException) as error:
        with servicios_disponibles():
            raise ChatOcupado("ocupado")
    assert error.value.status_code == 429


# --- Qwen: fila de generación y fallas ---------------------------------------------------------


def test_fila_de_generacion_llena_no_espera_para_siempre():
    generador = OllamaAcademico("http://127.0.0.1:9", "qwen", espera_maxima=0.05)
    generador._fila.acquire()  # otra generación ocupa la GPU
    with pytest.raises(GeneracionNoDisponible):
        generador.redactar("¿veré pentesting?", MODULOS_V5[:1])


class GeneradorCaido:
    def redactar(self, pregunta, fichas):
        raise GeneracionNoDisponible("Ollama no responde")


def test_si_qwen_no_responde_se_avisa_en_lugar_de_fallar():
    # Antes, la solicitud completa terminaba en un error 503.
    s = replace(servicios(similitud=0.5), generador=GeneradorCaido())
    (r,) = charlar(s, "¿veremos pentesting?")
    assert r.estado == "informacion_insuficiente"
    assert r.respuesta.startswith(CONTENIDOS_NO_DISPONIBLES)
