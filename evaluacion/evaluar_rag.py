"""Evaluación del RAG académico con la base y el Ollama locales.

Mide por separado la recuperación (qué módulo queda primero y con qué similitud)
y la respuesta completa (estado esperado y texto para revisar a mano).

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

CONVOCATORIA_ID = 1  # V5 de Ciberseguridad en la base local

# (pregunta, módulo esperado en la búsqueda o None, estado esperado de la respuesta)
CASOS = [
    # Paráfrasis de referencia del traspaso, con y sin signos y con errores habituales.
    ("voy a aprender a protejer sitios web", 4, "respondida"),
    ("¿Voy a aprender a proteger sitios web?", 4, "respondida"),
    ("vere como integrar controles desde desarrollo hasta despliegue?", 5, "respondida"),
    ("¿veremos gestión de riesgos?", 1, "respondida"),
    ("¿Vamos a hacer pentesting?", 2, "respondida"),
    ("como reportar vulnerabilidades encontradas", 2, "respondida"),
    ("¿Se estudia malware?", 3, "respondida"),
    ("que hacer ante un incidente de seguridad", 3, "respondida"),
    ("automatizar pruebas de seguridad en el pipeline", 5, "respondida"),
    ("hay que hacer una monografia?", 6, "respondida"),
    # Detalles que ninguna ficha contiene: deben quedar sin respuesta.
    ("¿Qué herramientas de análisis estático enseñan?", None, "informacion_insuficiente"),
    ("veremos inyeccion sql y xss?", 4, "informacion_insuficiente"),
    ("¿Qué nivel de Python necesito?", None, "informacion_insuficiente"),
    # Fuera del alcance de los contenidos.
    ("¿hay estacionamiento en la universidad?", None, "informacion_insuficiente"),
    ("¿Cuánto cuesta el diplomado?", None, "informacion_insuficiente"),
    ("hola", None, "informacion_insuficiente"),
]


def evaluar_busqueda() -> None:
    modulos = catalogo.listar_modulos(CONVOCATORIA_ID)
    aciertos = esperados = 0
    print(f"Umbral de similitud: {umbral_similitud:.2f}\n")
    for pregunta, esperado, _ in CASOS:
        candidatos = buscador_academico.ordenar(pregunta.strip("¿?"), modulos)
        primero, segundo = candidatos[0], candidatos[1]
        if esperado is not None:
            esperados += 1
            aciertos += primero.modulo.orden == esperado
            marca = "OK " if primero.modulo.orden == esperado else "MAL"
        else:
            marca = " - "
        pasa = "pasa" if primero.similitud >= umbral_similitud else "bajo"
        print(
            f"{marca} esperado={esperado or '-'} primero={primero.modulo.orden} "
            f"({primero.similitud:.3f}, {pasa}) segundo={segundo.modulo.orden} "
            f"({segundo.similitud:.3f}) | {pregunta}"
        )
    print(f"\nRecuperación: {aciertos}/{esperados} en primer lugar.")


def evaluar_respuestas() -> None:
    aciertos = 0
    for pregunta, _, estado_esperado in CASOS:
        inicio = perf_counter()
        r = atender_consulta_academica(
            catalogo,
            generador,
            CONVOCATORIA_ID,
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
