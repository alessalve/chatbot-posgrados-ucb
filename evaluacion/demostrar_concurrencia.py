"""Demostración visual de los turnos y de la fila de generación de Qwen.

Ejecuta cinco escenarios con hilos reales y las clases reales del chat (Turnos y
OllamaAcademico). Solo el TRABAJO de cada mensaje es simulado (una pausa en lugar
de consultar la base u Ollama), para que los tiempos sean exactos y se pueda
mostrar sin el servidor ni los modelos. Al final de cada escenario dibuja una línea
de tiempo:

    ····  esperando turno      ████  atendiéndose      ✘  rechazado

Uso, desde la raíz del repositorio:
    .\\.venv\\Scripts\\python.exe -m evaluacion.demostrar_concurrencia          (los cinco)
    .\\.venv\\Scripts\\python.exe -m evaluacion.demostrar_concurrencia 4        (solo el 4)
"""

import io
import json
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from unittest.mock import patch

from app.adaptadores.entrada.http.errores import servicios_disponibles
from app.adaptadores.salida.ollama.generador import OllamaAcademico
from app.aplicacion.chat.atencion import CONTENIDOS_NO_DISPONIBLES
from app.aplicacion.chat.turnos import Turnos
from app.aplicacion.errores import ChatOcupado, GeneracionNoDisponible

sys.stdout.reconfigure(encoding="utf-8")

ESCALA = 0.1  # segundos por carácter en la línea de tiempo


@dataclass
class Registro:
    nombre: str
    llegada: float
    inicio: float | None = None
    fin: float | None = None
    resultado: str = ""


class Reloj:
    def __init__(self):
        self.cero = time.perf_counter()

    def ahora(self) -> float:
        return time.perf_counter() - self.cero


def lanzar(tareas, separacion=0.05):
    """Arranca un hilo por tarea, separados unos milisegundos para fijar el orden de llegada."""
    hilos = [threading.Thread(target=t) for t in tareas]
    for hilo in hilos:
        hilo.start()
        time.sleep(separacion)
    for hilo in hilos:
        hilo.join()


def mensaje(turnos: Turnos, reloj: Reloj, conversacion: str, nombre: str, duracion: float, registros):
    """Un mensaje que pide turno y luego «trabaja» `duracion` segundos."""

    def atender():
        r = Registro(nombre, reloj.ahora())
        registros.append(r)
        try:
            with servicios_disponibles():  # el mismo traductor de errores que usa el endpoint
                with turnos.turno(conversacion):
                    r.inicio = reloj.ahora()
                    time.sleep(duracion)  # aquí iría la base, los embeddings o Qwen
                    r.fin = reloj.ahora()
                    r.resultado = "200 respondido"
        except Exception as error:  # HTTPException 429
            r.fin = reloj.ahora()
            r.resultado = f"{error.status_code} {error.detail}"

    return atender


def dibujar(registros: list[Registro]) -> None:
    final = max(r.fin for r in registros)
    columnas = int(final / ESCALA) + 2
    regla = "".join(f"{s}s".ljust(int(1 / ESCALA)) for s in range(int(final) + 2))[:columnas]
    ancho = max(len(r.nombre) for r in registros)
    print(f"   {'':<{ancho}}  {regla}")
    for r in sorted(registros, key=lambda r: r.llegada):
        llegada = round(r.llegada / ESCALA)
        if r.inicio is None:  # nunca consiguió turno
            barra = " " * llegada + "·" * (round(r.fin / ESCALA) - llegada) + "✘"
        else:
            inicio, fin = round(r.inicio / ESCALA), round(r.fin / ESCALA)
            barra = " " * llegada + "·" * (inicio - llegada) + "█" * max(fin - inicio, 1)
        print(f"   {r.nombre:<{ancho}}  {barra.ljust(columnas)}  {r.resultado}")
    print()


def titulo(numero: int, texto: str, configuracion: str) -> None:
    print(f"\n{numero}. {texto}")
    print(f"   Configuración: {configuracion}\n")


# --- Escenarios ---------------------------------------------------------------------------------


def escenario_1():
    titulo(1, "Varias conversaciones al mismo tiempo",
           "máximo 5 simultáneos · cada mensaje tarda 1 s")
    turnos, reloj, registros = Turnos(maximo_simultaneos=5, espera_maxima=10), Reloj(), []
    lanzar([mensaje(turnos, reloj, f"whatsapp:numero-{n}", f"Número {n}", 1.0, registros)
            for n in range(1, 6)])
    dibujar(registros)
    total = max(r.fin for r in registros)
    print(f"   Las 5 se atienden juntas: terminan en {total:.1f} s")


def escenario_2():
    titulo(2, "Una conversación con varios mensajes seguidos",
           "la misma persona envía 3 mensajes sin esperar respuesta · cada uno tarda 1 s")
    turnos, reloj, registros = Turnos(maximo_simultaneos=5, espera_maxima=10), Reloj(), []
    textos = ["Mensaje 1: Hola", "Mensaje 2: ¿Cuánto cuesta el de robótica?", "Mensaje 3: ¿Y en cuotas?"]
    lanzar([mensaje(turnos, reloj, "whatsapp:numero-1", t, 1.0, registros) for t in textos])
    dibujar(registros)
    print("   Llegan casi juntos, pero se atienden de a uno y en orden: el 2 empieza cuando")
    print("   termina el 1, así ya ve lo que el 1 guardó (por ejemplo, el programa elegido).")


def escenario_3():
    titulo(3, "Máximo de conversaciones ocupado: se espera",
           "máximo 2 simultáneos · espera máxima 5 s · cada mensaje tarda 1 s")
    turnos, reloj, registros = Turnos(maximo_simultaneos=2, espera_maxima=5), Reloj(), []
    lanzar([mensaje(turnos, reloj, f"whatsapp:numero-{n}", f"Número {n}", 1.0, registros)
            for n in range(1, 5)])
    dibujar(registros)
    print("   Los números 3 y 4 encuentran los 2 lugares ocupados: esperan (····) a que")
    print("   se libere uno y luego se atienden. Nadie recibe un error.")


def escenario_4():
    titulo(4, "Tiempo de espera superado: se rechaza con 429",
           "máximo 1 simultáneo · espera máxima 1,5 s · cada mensaje tarda 1 s")
    turnos, reloj, registros = Turnos(maximo_simultaneos=1, espera_maxima=1.5), Reloj(), []
    lanzar([mensaje(turnos, reloj, f"whatsapp:numero-{n}", f"Número {n}", 1.0, registros)
            for n in range(1, 4)])
    dibujar(registros)
    print("   El número 2 espera menos de 1,5 s y se atiende. El número 3 necesitaría esperar")
    print("   unos 2 s: al cumplir 1,5 s se rinde (✘) y el chat responde 429 «intenta en un")
    print("   momento», en lugar de dejar a la persona esperando sin límite.")


class QwenSimulado:
    """Reemplaza la llamada HTTP a Ollama por una generación de `duracion` segundos.

    Solo se llega aquí después de conseguir lugar en la fila, así que este es el
    momento en que la consulta empieza a atenderse.
    """

    def __init__(self, duracion: float, reloj: Reloj, registro_del_hilo: dict):
        self.duracion = duracion
        self.reloj = reloj
        self.registro_del_hilo = registro_del_hilo

    @contextmanager
    def __call__(self, solicitud, timeout):
        self.registro_del_hilo[threading.get_ident()].inicio = self.reloj.ahora()
        time.sleep(self.duracion)
        yield io.BytesIO(json.dumps({"message": {"content": "{}"}}).encode())


def escenario_5():
    titulo(5, "Fila de generación de Qwen llena",
           "1 generación a la vez (GPU de 4 GB) · espera máxima 2 s · cada generación tarda 1,5 s")
    # El generador REAL del chat; solo se reemplaza la llamada de red a Ollama.
    generador = OllamaAcademico("http://ollama-simulado", "qwen", espera_maxima=2)
    reloj, registros, registro_del_hilo = Reloj(), [], {}

    def consulta(nombre):
        def atender():
            r = Registro(nombre, reloj.ahora())
            registros.append(r)
            registro_del_hilo[threading.get_ident()] = r
            try:
                # _llamar toma un lugar en la fila (semáforo), llama a Ollama y lo suelta.
                generador._llamar({"messages": []}, timeout=10)
                r.fin = reloj.ahora()
                r.resultado = "Qwen redactó la respuesta"
            except GeneracionNoDisponible:
                r.fin = reloj.ahora()
                r.resultado = "fila llena → aviso de «muchas consultas»"
        return atender

    qwen = QwenSimulado(1.5, reloj, registro_del_hilo)
    with patch("app.adaptadores.salida.ollama.generador.urlopen", qwen):
        lanzar([consulta(f"Consulta {n}") for n in range(1, 4)])
    dibujar(registros)
    print("   Solo las preguntas que necesitan a Qwen hacen esta fila (las de reglas, índice o")
    print("   embeddings no). La consulta 2 espera y se atiende; la 3 superaría los 2 s, así que")
    print("   el chat no se cae: responde con este aviso en lugar del contenido del módulo:")
    print(f"   «{CONTENIDOS_NO_DISPONIBLES}»")


ESCENARIOS = [escenario_1, escenario_2, escenario_3, escenario_4, escenario_5]


def main() -> None:
    elegidos = [int(n) for n in sys.argv[1:]] or range(1, len(ESCENARIOS) + 1)
    print("Leyenda:  ···· esperando turno   ████ atendiéndose   ✘ rechazado")
    for numero in elegidos:
        ESCENARIOS[numero - 1]()


if __name__ == "__main__":
    main()
