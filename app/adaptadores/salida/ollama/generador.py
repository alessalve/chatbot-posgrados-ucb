"""Redacción de respuestas académicas con Qwen: implementa GeneradorAcademico."""

import json
import logging
import threading
from time import perf_counter
from urllib.request import Request, urlopen

from app.aplicacion.errores import GeneracionNoDisponible
from app.dominio.academico import DatosModulo, RedaccionAcademica

logger = logging.getLogger(__name__)

INSTRUCCIONES = """\
Eres el asistente de orientación de posgrados de la Universidad Católica Boliviana \
«San Pablo». Respondes a postulantes usando únicamente las descripciones de los módulos \
del programa que se te entregan. Cada módulo empieza con su número entre corchetes.

Devuelve un JSON con estos campos:
- respaldada: true solo si un módulo responde directamente la pregunta.
- modulo: el número del módulo que responde la pregunta, o 0 si ninguno lo hace.
- evidencia: las pocas palabras de la descripción de ese módulo, copiadas tal cual, que \
sustentan la respuesta.
- explicacion: UNA sola oración breve, de menos de 25 palabras, en segunda persona y con \
tono amable, que responda la pregunta con lo que dice la evidencia. Si la pregunta es de \
sí o no, empieza con «Sí,». Habla directamente del contenido: no menciones la descripción, \
la información proporcionada ni el nombre o número del módulo. No agregues herramientas, \
técnicas, lenguajes, procedimientos, ejemplos ni conclusiones que no estén escritos en \
la descripción.

Si la pregunta nombra un tema concreto, por ejemplo una vulnerabilidad, un ataque, una \
herramienta, un lenguaje de programación o un nivel de profundidad, y ese tema no está \
escrito en el nombre o la descripción de un módulo, respaldada es false, modulo es 0 y \
evidencia y explicacion quedan vacías (""). Una descripción general no confirma un tema \
concreto: «vulnerabilidades comunes» no confirma que se vea una vulnerabilidad específica."""

ESQUEMA_RESPUESTA = {
    "type": "object",
    "properties": {
        "respaldada": {"type": "boolean"},
        "modulo": {"type": "integer"},
        "evidencia": {"type": "string"},
        "explicacion": {"type": "string"},
    },
    "required": ["respaldada", "modulo", "evidencia", "explicacion"],
}


def segundos(nanosegundos: int | None) -> float:
    return (nanosegundos or 0) / 1e9


class OllamaAcademico:
    """Redacta con Qwen. Tres decisiones de rendimiento, medidas el 29/11/2026:

    - keep_alive: Ollama descarga el modelo tras 5 minutos sin uso por defecto, y
      volver a cargarlo costaba 12–17 s. Con un keep_alive largo queda en memoria.
    - num_ctx 2048: la solicitud usa unos 400 tokens de entrada y hasta 200 de salida.
      La ventana de 4096 reservaba memoria de más y tardaba más en cargar. Las opciones
      deben ser SIEMPRE las mismas: si cambian, Ollama recarga el modelo.
    - Fila de generación: la GPU de 4 GB atiende una generación a la vez; las demás
      esperan su turno aquí, como máximo `espera_maxima` segundos.
    """

    def __init__(
        self,
        url_base: str,
        modelo: str,
        *,
        num_ctx: int = 2048,
        keep_alive: str = "2h",
        generaciones_simultaneas: int = 1,
        espera_maxima: float = 60,
    ):
        self.url_base = url_base.rstrip("/")
        self.modelo = modelo
        self.opciones = {"temperature": 0, "num_ctx": num_ctx, "num_predict": 200}
        self.keep_alive = keep_alive
        self.espera_maxima = espera_maxima
        self._fila = threading.BoundedSemaphore(generaciones_simultaneas)

    def _llamar(self, datos: dict, timeout: float, num_predict: int | None = None) -> dict:
        # num_predict solo limita la salida: cambiarlo no obliga a recargar el modelo.
        opciones = self.opciones if num_predict is None else {**self.opciones, "num_predict": num_predict}
        solicitud = Request(
            f"{self.url_base}/api/chat",
            data=json.dumps(
                {**datos, "model": self.modelo, "stream": False, "think": False,
                 "options": opciones, "keep_alive": self.keep_alive}
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        if not self._fila.acquire(timeout=self.espera_maxima):
            raise GeneracionNoDisponible("La fila de generación está llena.")
        try:
            with urlopen(solicitud, timeout=timeout) as respuesta:
                return json.load(respuesta)
        finally:
            self._fila.release()

    def precalentar(self) -> None:
        """Carga el modelo con las mismas opciones que usa redactar (una palabra de salida)."""
        datos = {"messages": [{"role": "user", "content": "hola"}]}
        inicio = perf_counter()
        try:
            cuerpo = self._llamar(datos, timeout=300, num_predict=1)
            logger.info("Qwen cargado en %.1f s (carga %.1f s)", perf_counter() - inicio,
                        segundos(cuerpo.get("load_duration")))
        except (OSError, ValueError, GeneracionNoDisponible) as error:
            logger.warning("No se pudo precargar Qwen: %s", error)

    def redactar(
        self, pregunta: str, fichas: list[DatosModulo]
    ) -> RedaccionAcademica:
        # El nombre ayuda a entender el módulo; la evidencia debe salir de la descripción
        # (la verificación del dominio la busca ahí).
        contexto = "\n".join(
            f"[{ficha.orden}] {ficha.nombre}: {ficha.descripcion}" for ficha in fichas
        )
        datos = {
            "format": ESQUEMA_RESPUESTA,
            "messages": [
                {"role": "system", "content": INSTRUCCIONES},
                {
                    "role": "user",
                    "content": f"Módulos:\n{contexto}\n\nPregunta del postulante: {pregunta}",
                },
            ],
        }

        try:
            cuerpo = self._llamar(datos, timeout=90)
            texto = cuerpo["message"]["content"]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise GeneracionNoDisponible("No se obtuvo una respuesta de Ollama.") from error

        logger.info(
            "Generación: total %.2f s | carga %.2f s | lectura %s tokens en %.2f s | "
            "escritura %s tokens en %.2f s | motivo de fin: %s",
            segundos(cuerpo.get("total_duration")),
            segundos(cuerpo.get("load_duration")),
            cuerpo.get("prompt_eval_count"),
            segundos(cuerpo.get("prompt_eval_duration")),
            cuerpo.get("eval_count"),
            segundos(cuerpo.get("eval_duration")),
            cuerpo.get("done_reason"),
        )
        logger.info("Salida del modelo: %r", texto)

        if cuerpo.get("done_reason") == "length":
            raise GeneracionNoDisponible("La respuesta de Ollama quedó truncada.")

        try:
            salida = json.loads(texto)
            return RedaccionAcademica(
                respaldada=bool(salida["respaldada"]),
                modulo_orden=int(salida["modulo"]),
                evidencia=str(salida["evidencia"]),
                explicacion=str(salida["explicacion"]),
            )
        except (ValueError, KeyError, TypeError) as error:
            raise GeneracionNoDisponible("Ollama devolvió un JSON inválido.") from error
