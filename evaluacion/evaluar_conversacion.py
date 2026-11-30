"""Evaluación de la detección de temas con EmbeddingGemma (sin Qwen).

Mide si cada mensaje de referencia se asigna al tema esperado. Los mensajes con
tema esperado «contenido» o None deben quedar por debajo del umbral, o en
«contenido»: así el chat los envía a la búsqueda en las fichas de los módulos.

Uso, desde la raíz del repositorio, con Ollama activo:
    .\\.venv\\Scripts\\python.exe -m evaluacion.evaluar_conversacion
"""

import sys

from app.conversacion import detectar_temas
from app.main import servicios_chat, umbral_tema

# (mensaje, temas esperados). [] = ningún tema sobre el umbral.
CASOS = [
    ("Buen día, me puede dar información sobre el diplomado de ciberseguridad de desarrollo y operaciones", ["informacion_general"]),
    ("hola", ["saludo"]),
    ("Hola buenas tardes", ["saludo"]),
    ("gracias, eso era todo", ["despedida"]),
    ("cuando inicia?", ["fechas"]),
    ("¿Hasta cuándo son las clases?", ["fechas"]),
    ("¿Las clases son en vivo?", ["modalidad"]),
    ("que dias pasan clases", ["modalidad"]),
    ("cuanto sale el diplomado", ["inversion"]),
    ("¿Se puede pagar en cuotas?", ["inversion"]),
    ("precio?", ["inversion"]),
    ("me pasas el numero de cuenta", ["medios_pago"]),
    ("¿puedo pagar por transferencia?", ["medios_pago"]),
    ("como hago para inscribirme", ["inscripcion"]),
    ("quiero inscribirme, que hago", ["inscripcion"]),
    ("que papeles tengo que presentar", ["requisitos"]),
    ("soy egresado de la UCB, tengo descuento?", ["descuentos"]),
    ("quien da las clases", ["docentes"]),
    ("¿Quiénes son los profesores?", ["docentes"]),
    ("que modulos tiene", ["malla"]),
    ("voy a aprender a protejer sitios web", ["contenido"]),
    ("¿Se estudia malware?", ["contenido"]),
    ("¿Cuánto cuesta y cuándo empieza?", ["inversion", "fechas"]),
    ("Hola, ¿cómo me inscribo?", ["saludo", "inscripcion"]),
    ("¿Quiénes son los docentes y cuánto cuesta?", ["docentes", "inversion"]),
    # Deben ir a la búsqueda en los módulos o quedar sin tema.
    ("veremos inyeccion sql?", []),
    ("¿Qué nivel de Python necesito?", []),
    ("¿hay estacionamiento en la universidad?", []),
    ("recetas de cocina", []),
    ("asdfgh", []),
]

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    clasificador = servicios_chat.clasificador
    aciertos = 0
    print(f"Umbral de tema: {umbral_tema:.2f}\n")
    for mensaje, esperados in CASOS:
        obtenidos = detectar_temas(clasificador, mensaje, umbral_tema)
        # Sin tema y «contenido» terminan igual: en la búsqueda de las fichas.
        correcto = obtenidos == esperados or (not esperados and obtenidos == ["contenido"])
        aciertos += correcto
        print(f"{'OK ' if correcto else 'MAL'} esperado={esperados} obtenido={obtenidos} | {mensaje}")
    print(f"\nCorrectos: {aciertos}/{len(CASOS)}.")
