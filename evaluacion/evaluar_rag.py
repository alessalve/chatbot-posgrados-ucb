"""Evaluación del RAG académico con la base y el Ollama locales.

Mide por separado la recuperación (qué módulo queda primero y con qué similitud)
y la respuesta completa (estado esperado y texto para revisar a mano). Cada pregunta
se hace sobre los módulos de UN programa, como en el chat (el programa elegido).

Calibración del 09/12/2026 (umbral 0,30 y dos fichas): 22/22 módulos correctos en
primer lugar y 32/33 estados. Las preguntas con respuesta quedan en 0,31 o más; las
de contenido sin respuesta, en 0,27 o menos. «¿Cuánto cuesta el diplomado?» llega a
0,34 por la palabra «diplomado», pero en el chat la responde el tema de inversión y
aquí Qwen la rechaza. El único error es «¿veremos inyección SQL y XSS?»: Qwen la da
por respondida con «vulnerabilidades comunes».

Uso, desde la raíz del repositorio, con PostgreSQL y Ollama activos:
    .\\.venv\\Scripts\\python.exe -m evaluacion.evaluar_rag
    .\\.venv\\Scripts\\python.exe -m evaluacion.evaluar_rag --solo-busqueda
"""

import argparse
import sys
from time import perf_counter

from app.aplicacion.consultas.academica import atender_consulta_academica
from app.composicion import construir
from app.configuracion import cargar_configuracion

config = cargar_configuracion()
componentes = construir(config)
catalogo = componentes.academico
generador = componentes.generador
buscador_academico = componentes.buscador
umbral_similitud = config.umbral_similitud
maximo_fichas = config.maximo_fichas

CIBERSEGURIDAD = "Diplomado en Ciberseguridad de Desarrollo y Operaciones"
CIENCIA_DE_DATOS = "Diplomado en Ciencia de Datos y Machine Learning"
ROBOTICA = "Diplomado en Automatización y Robótica Industrial"
SIG = "Diplomado en Sistemas Integrados de Gestión de Calidad, Seguridad y Medio Ambiente"

# (programa, pregunta, módulo esperado en la búsqueda o None, estado esperado de la respuesta)
CASOS = [
    # Paráfrasis de referencia del traspaso, con y sin signos y con errores habituales.
    (CIBERSEGURIDAD, "voy a aprender a protejer sitios web", 4, "respondida"),
    (CIBERSEGURIDAD, "¿Voy a aprender a proteger sitios web?", 4, "respondida"),
    (CIBERSEGURIDAD, "vere como integrar controles desde desarrollo hasta despliegue?", 5, "respondida"),
    (CIBERSEGURIDAD, "¿veremos gestión de riesgos?", 1, "respondida"),
    (CIBERSEGURIDAD, "¿Vamos a hacer pentesting?", 2, "respondida"),
    (CIBERSEGURIDAD, "como reportar vulnerabilidades encontradas", 2, "respondida"),
    (CIBERSEGURIDAD, "¿Se estudia malware?", 3, "respondida"),
    (CIBERSEGURIDAD, "que hacer ante un incidente de seguridad", 3, "respondida"),
    (CIBERSEGURIDAD, "automatizar pruebas de seguridad en el pipeline", 5, "respondida"),
    (CIBERSEGURIDAD, "hay que hacer una monografia?", 6, "respondida"),
    # Detalles que ninguna ficha contiene: deben quedar sin respuesta.
    (CIBERSEGURIDAD, "¿Qué herramientas de análisis estático enseñan?", None, "informacion_insuficiente"),
    (CIBERSEGURIDAD, "veremos inyeccion sql y xss?", 4, "informacion_insuficiente"),
    (CIBERSEGURIDAD, "¿Qué nivel de Python necesito?", None, "informacion_insuficiente"),
    # Fuera del alcance de los contenidos, o de otro programa.
    (CIBERSEGURIDAD, "¿hay estacionamiento en la universidad?", None, "informacion_insuficiente"),
    (CIBERSEGURIDAD, "¿Cuánto cuesta el diplomado?", None, "informacion_insuficiente"),
    (CIBERSEGURIDAD, "¿veremos Power BI?", None, "informacion_insuficiente"),
    (CIBERSEGURIDAD, "hola", None, "informacion_insuficiente"),
    # Ciencia de Datos.
    (CIENCIA_DE_DATOS, "¿veremos Power BI?", 5, "respondida"),
    (CIENCIA_DE_DATOS, "se enseña pandas?", 2, "respondida"),
    (CIENCIA_DE_DATOS, "aprenderé SQL?", 4, "respondida"),
    (CIENCIA_DE_DATOS, "veremos machine learning?", 6, "respondida"),
    (CIENCIA_DE_DATOS, "hay estadística inferencial?", 3, "respondida"),
    (CIENCIA_DE_DATOS, "cómo hacer backups de una base de datos", 4, "respondida"),
    (CIENCIA_DE_DATOS, "¿veremos deep learning con TensorFlow?", None, "informacion_insuficiente"),
    (CIENCIA_DE_DATOS, "¿Vamos a hacer pentesting?", None, "informacion_insuficiente"),
    # Automatización y Robótica.
    (ROBOTICA, "se programa PLC?", 3, "respondida"),
    (ROBOTICA, "veremos SCADA?", 4, "respondida"),
    (ROBOTICA, "trabajaremos con robots ABB?", 5, "respondida"),
    (ROBOTICA, "se ve neumática?", 2, "respondida"),
    (ROBOTICA, "medición de temperatura y presión", 1, "respondida"),
    (ROBOTICA, "veremos arduino?", None, "informacion_insuficiente"),
    (ROBOTICA, "¿veremos Power BI?", None, "informacion_insuficiente"),
    # Sistemas Integrados de Gestión: sin descripciones cargadas, nada que buscar.
    (SIG, "¿veremos auditorías de calidad?", None, "informacion_insuficiente"),
]


def convocatorias() -> dict[str, int]:
    return {v.programa: v.id for v in componentes.oferta.listar_vigentes()}


def evaluar_busqueda() -> None:
    ids = convocatorias()
    aciertos = esperados = 0
    positivos, negativos = [], []
    print(f"Umbral de similitud: {umbral_similitud:.2f} · máximo de fichas: {maximo_fichas}\n")
    for programa, pregunta, esperado, _ in CASOS:
        modulos = catalogo.listar_modulos(ids[programa])
        if not modulos:
            print(f" -  sin módulos con descripción | {pregunta}")
            continue
        candidatos = buscador_academico.ordenar(pregunta.strip("¿?"), modulos)
        primero, segundo = candidatos[0], candidatos[1]
        if esperado is not None:
            esperados += 1
            aciertos += primero.modulo.orden == esperado
            positivos.append(primero.similitud)
            marca = "OK " if primero.modulo.orden == esperado else "MAL"
        else:
            negativos.append(primero.similitud)
            marca = " - "
        pasa = "pasa" if primero.similitud >= umbral_similitud else "bajo"
        print(
            f"{marca} esperado={esperado or '-'} primero={primero.modulo.orden} "
            f"({primero.similitud:.3f}, {pasa}) segundo={segundo.modulo.orden} "
            f"({segundo.similitud:.3f}) | {pregunta}"
        )
    print(f"\nRecuperación: {aciertos}/{esperados} en primer lugar.")
    print(f"Similitud con respuesta: mínima {min(positivos):.3f} · sin respuesta: máxima {max(negativos):.3f}")


def evaluar_respuestas() -> None:
    ids = convocatorias()
    aciertos = 0
    for programa, pregunta, _, estado_esperado in CASOS:
        inicio = perf_counter()
        r = atender_consulta_academica(
            catalogo,
            generador,
            ids[programa],
            None,
            pregunta,
            buscador=buscador_academico,
            umbral_similitud=umbral_similitud,
            maximo_fichas=maximo_fichas,
        )
        segundos = perf_counter() - inicio
        acierto = r.estado == estado_esperado
        aciertos += acierto
        print(f"\n{'OK ' if acierto else 'MAL'} [{segundos:.1f} s] {pregunta}")
        print(f"    esperado={estado_esperado} obtenido={r.estado}")
        print("    " + r.respuesta.replace("\n", "\n    "))
    print(f"\nEstados correctos: {aciertos}/{len(CASOS)}.")
    print("Revisa a mano que cada explicación solo use lo que dice la ficha.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--solo-busqueda", action="store_true")
    argumentos = parser.parse_args()
    evaluar_busqueda()
    if not argumentos.solo_busqueda:
        evaluar_respuestas()
