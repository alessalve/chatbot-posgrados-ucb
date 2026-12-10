"""Evaluación de la detección de temas con EmbeddingGemma (sin Qwen).

Mide si cada mensaje de referencia se asigna al tema esperado. Los mensajes con
tema esperado «contenido» o None deben quedar por debajo del umbral, o en
«contenido»: así el chat los envía a la búsqueda en las fichas de los módulos.

Uso, desde la raíz del repositorio, con Ollama activo:
    .\\.venv\\Scripts\\python.exe -m evaluacion.evaluar_conversacion
"""

import sys
from dataclasses import replace

from app.aplicacion.chat.atencion import responder
from app.aplicacion.chat.interpretacion import detectar_temas
from app.dominio.conversacion import Conversacion
from app.composicion import construir
from app.configuracion import cargar_configuracion

config = cargar_configuracion()


class SinRegistro:
    """La evaluación no escribe en la base: las derivaciones y los contactos se descartan."""

    def guardar_contacto(self, *args):
        return 0

    def registrar_interes(self, *args):
        pass

    def crear_consulta(self, *args):
        return 0

    def vincular_consultas(self, *args):
        return 0


servicios_chat = replace(construir(config).chat, interesados=SinRegistro())
umbral_tema = config.umbral_tema

# (mensaje, temas esperados). [] = ningún tema sobre el umbral.
CASOS = [
    ("Buen día, me puede dar información sobre el diplomado de ciberseguridad de desarrollo y operaciones", ["saludo", "informacion_general"]),
    ("hola", ["saludo"]),
    ("Hola buenas tardes", ["saludo"]),
    ("gracias, eso era todo", ["despedida"]),
    ("cuando inicia?", ["fechas"]),
    ("¿cuánto tiempo dura?", ["duracion"]),
    ("¿y por pronto pago?", ["descuentos"]),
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

# Mensajes reales del piloto del 23/11/2026, evaluados con el flujo completo
# (responder): incluye las reglas de perfil, número suelto y docente nombrado.
# (mensaje, temas que debe atender la respuesta, sin el saludo)
CASOS_PILOTO = [
    ("Hola, qué modalidad es el diplomado de ciberseguridad?", ["modalidad"]),
    ("el diplmado es virtual o presencial?", ["modalidad"]),
    ("que docentes estan dando el diplomado", ["docentes"]),
    ("puede darme información del diplmado", ["informacion_general"]),
    ("soy alumni, como puedo inscribirme", ["inscripcion"]),
    ("soy estudiante que se quiere titular con diplmado", ["inscripcion"]),
    ("quiero titularme con el diplomado", ["inscripcion"]),
    ("cuanto cuesta el diplomado", ["inversion"]),
    ("que perfil debo tener", ["publico_objetivo"]),
    ("galaburda", ["docentes"]),
    ("que diplomado hay de sistemas", ["programas"]),
    ("cuando termina el diplomado de sistemas", ["fechas"]),
    ("como puedo inscribirme", ["inscripcion"]),
    ("titulación con diplomado", ["inscripcion"]),
    ("inscribirme con titulacion diplomado", ["inscripcion"]),
    ("inscribirme con titulación via diplomado", ["inscripcion"]),
    ("¿Cuánto cuesta y cuándo empieza?", ["inversion", "fechas"]),
    ("que requisitos hay para inscribirse", ["requisitos"]),
    ("1", []),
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
    print(f"\nDetección de temas: {aciertos}/{len(CASOS)}.\n")

    # Cada mensaje en una conversación nueva que no se guarda en la base.
    aciertos_piloto = 0
    for mensaje, esperados in CASOS_PILOTO:
        _, obtenidos, _ = responder(servicios_chat, Conversacion(0), mensaje)
        correcto = obtenidos == esperados
        aciertos_piloto += correcto
        print(f"{'OK ' if correcto else 'MAL'} esperado={esperados} obtenido={obtenidos} | {mensaje}")
    print(f"\nCasos del piloto (flujo completo): {aciertos_piloto}/{len(CASOS_PILOTO)}.")
