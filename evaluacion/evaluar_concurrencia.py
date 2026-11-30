"""Prueba de carga del chat real: varias conversaciones escribiendo al mismo tiempo.

Envía mensajes por HTTP al servidor en marcha (PostgreSQL y Ollama reales), cada
conversación desde su propio hilo, y comprueba:

1. Paralelismo: primero llega una pregunta LENTA (necesita a Qwen, varios segundos)
   y enseguida N-1 preguntas RÁPIDAS de otras conversaciones (reglas, base, índice).
   En paralelo, las rápidas terminan mientras la lenta todavía se está redactando.
   Si el servidor atendiera de a uno, las rápidas quedarían detrás de la lenta.
   (No se comparan tiempos totales: el de Qwen varía mucho de una corrida a otra.)
2. Orden: una misma conversación manda 3 mensajes seguidos sin esperar respuesta;
   deben responderse en el orden en que se enviaron y sin error 429.

Para ver el rechazo 429 en vivo, levanta el servidor con un solo lugar y una espera
corta (las variables de entorno tienen prioridad sobre .env):
    $env:CHAT_MAXIMO_SIMULTANEOS = "1"; $env:CHAT_ESPERA_MAXIMA = "2"

Las conversaciones se crean con el prefijo «carga-» para poder borrarlas después.

Uso, desde la raíz del repositorio, con el servidor levantado en el puerto 8000:
    .\\.venv\\Scripts\\python.exe -m evaluacion.evaluar_concurrencia
    .\\.venv\\Scripts\\python.exe -m evaluacion.evaluar_concurrencia --conversaciones 10
"""

import argparse
import json
import secrets
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.configuracion import cargar_configuracion

sys.stdout.reconfigure(encoding="utf-8")

# Paráfrasis sin coincidencia literal en la malla: pasa por embeddings y Qwen.
LENTA = "¿Se estudia malware?"
# Se responden con reglas, la base o el índice invertido, sin Qwen.
RAPIDAS = [
    "¿Cuándo inician las clases?",
    "¿Cuánto cuesta el diplomado?",
    "¿Qué requisitos necesito para inscribirme?",
    "¿Veremos gestión de riesgos?",
    "¿Las clases son virtuales?",
    "¿Cómo me inscribo si quiero titularme vía diplomado?",
    "¿Tienen descuento para exalumnos?",
    "¿Cuál es el horario de clases?",
    "¿Se puede pagar en cuotas?",
]
RAFAGA = ["Hola", "¿Cuánto cuesta?", "¿Y se puede pagar en cuotas?"]


def nueva_sesion() -> str:
    return f"carga-{secrets.token_hex(6)}"


def enviar(url: str, clave: str, sesion: str, texto: str, cero: float) -> dict:
    """Envía un mensaje; los tiempos se miden desde el cliente, relativos a `cero`."""
    solicitud = Request(
        f"{url}/chat/mensajes",
        data=json.dumps({"sesion": sesion, "texto": texto}).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Clave-Prueba": clave},
        method="POST",
    )
    inicio = time.perf_counter() - cero
    try:
        with urlopen(solicitud, timeout=180) as respuesta:
            cuerpo = json.load(respuesta)
            codigo = respuesta.status
    except HTTPError as error:
        cuerpo = json.loads(error.read().decode("utf-8", "replace") or "{}")
        codigo = error.code
    return {"texto": texto, "codigo": codigo, "inicio": inicio,
            "fin": time.perf_counter() - cero,
            "estado": cuerpo.get("estado") or cuerpo.get("detail", "")}


def en_hilos(trabajos, separacion: float) -> list[dict]:
    """Un hilo por trabajo, en el orden dado y separados `separacion` segundos."""
    resultados: list[dict] = []
    hilos = [threading.Thread(target=lambda t=t: resultados.append(t())) for t in trabajos]
    for hilo in hilos:
        hilo.start()
        time.sleep(separacion)
    for hilo in hilos:
        hilo.join()
    return resultados


def prueba_paralelismo(url: str, clave: str, cantidad: int) -> bool:
    print(f"\n1. {cantidad} conversaciones distintas escriben al mismo tiempo "
          f"(1 pregunta lenta y {cantidad - 1} rápidas)")
    preguntas = [LENTA] + [RAPIDAS[i % len(RAPIDAS)] for i in range(cantidad - 1)]
    cero = time.perf_counter()
    resultados = en_hilos(
        [lambda p=p: enviar(url, clave, nueva_sesion(), p, cero) for p in preguntas],
        separacion=0.1,  # la lenta llega primero
    )

    for r in sorted(resultados, key=lambda r: r["inicio"]):
        marca = "  ← lenta (Qwen)" if r["texto"] == LENTA else ""
        print(f"   {r['codigo']}  llega {r['inicio']:4.1f} s · termina {r['fin']:5.1f} s  "
              f"{r['estado'][:28]:<28} {r['texto']}{marca}")
    lenta = next(r for r in resultados if r["texto"] == LENTA)
    rapidas = [r for r in resultados if r["texto"] != LENTA]
    exitosas = all(r["codigo"] == 200 for r in resultados)
    sin_bloqueo = all(r["codigo"] == 200 and r["fin"] < lenta["fin"] for r in rapidas)
    print(f"   {'✔' if exitosas else '✘'} todas respondidas (200) · "
          f"{'✔' if sin_bloqueo else '✘'} las rápidas terminaron mientras Qwen seguía redactando")
    return exitosas and sin_bloqueo


def prueba_orden(url: str, clave: str) -> bool:
    print("\n2. Una misma conversación envía 3 mensajes seguidos sin esperar respuesta")
    sesion, cero = nueva_sesion(), time.perf_counter()
    resultados = en_hilos([lambda t=t: enviar(url, clave, sesion, t, cero) for t in RAFAGA],
                          separacion=0.05)

    por_fin = sorted(resultados, key=lambda r: r["fin"])
    for r in por_fin:
        print(f"   {r['codigo']}  llega {r['inicio']:4.2f} s · termina {r['fin']:4.1f} s  {r['texto']}")
    en_orden = [r["texto"] for r in por_fin] == RAFAGA
    sin_rechazo = all(r["codigo"] == 200 for r in resultados)
    print(f"   {'✔' if en_orden else '✘'} respondidos en orden · "
          f"{'✔' if sin_rechazo else '✘'} ninguno rechazado (429)")
    return en_orden and sin_rechazo


def main() -> None:
    argumentos = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    argumentos.add_argument("--url", default="http://127.0.0.1:8000")
    argumentos.add_argument("--conversaciones", type=int, default=5)
    opciones = argumentos.parse_args()
    if opciones.conversaciones < 2:
        sys.exit("Usa al menos 2 conversaciones.")

    clave = cargar_configuracion().clave_prueba
    if not clave:
        sys.exit("Configura CLAVE_PRUEBA en .env.")
    bien = prueba_paralelismo(opciones.url, clave, opciones.conversaciones)
    bien = prueba_orden(opciones.url, clave) and bien
    print("\nResultado:", "APROBADA" if bien else "CON FALLAS")
    sys.exit(0 if bien else 1)


if __name__ == "__main__":
    main()
