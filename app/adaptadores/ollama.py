import json
import logging
from urllib.request import Request, urlopen

from app.consultas import DatosModulo, GeneracionNoDisponible, RedaccionAcademica

logger = logging.getLogger("uvicorn.error")

INSTRUCCIONES = """\
Eres el asistente de orientación de posgrados de la Universidad Católica Boliviana \
«San Pablo». Respondes a postulantes usando únicamente las descripciones de los módulos \
que se te entregan. Cada módulo empieza con su número entre corchetes.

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
    def __init__(self, url_base: str, modelo: str):
        self.url_base = url_base.rstrip("/")
        self.modelo = modelo

    def redactar(
        self, pregunta: str, fichas: list[DatosModulo]
    ) -> RedaccionAcademica:
        contexto = "\n".join(
            f"[{ficha.orden}] {ficha.nombre}: {ficha.descripcion}" for ficha in fichas
        )
        datos = {
            "model": self.modelo,
            "stream": False,
            "think": False,
            "format": ESQUEMA_RESPUESTA,
            "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 200},
            "messages": [
                {"role": "system", "content": INSTRUCCIONES},
                {
                    "role": "user",
                    "content": f"Módulos:\n{contexto}\n\nPregunta del postulante: {pregunta}",
                },
            ],
        }

        solicitud = Request(
            f"{self.url_base}/api/chat",
            data=json.dumps(datos).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urlopen(solicitud, timeout=90) as respuesta:
                cuerpo = json.load(respuesta)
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
