"""La conversación con un interesado y lo que recuerda entre mensajes."""

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Literal

# convocatoria: eligió entre varios programas · perfil: cómo se inscribe ·
# datos_contacto: el chatbot pidió nombre y celular para derivar o avisar.
Pendiente = Literal["convocatoria", "perfil", "datos_contacto"]
Canal = Literal["web", "whatsapp"]

# Retención decidida el 30/11/2026: el contexto (programa, perfil y pregunta
# pendiente) dura 24 horas desde el último mensaje. Quien vuelve después empieza de
# nuevo y ve la oferta vigente de ese momento, no la que eligió días atrás.
VIGENCIA_CONTEXTO = timedelta(hours=24)

# Decisión del 08/12/2026: el chatbot responde hasta 10 mensajes por contexto. Desde el
# siguiente recomienda la atención humana y entrega el contacto que corresponde (sin
# decir que se llegó a un límite).
LIMITE_MENSAJES = 10


@dataclass
class Conversacion:
    """Entidad que conserva el contexto de una conversación: el programa y el perfil
    elegidos, la persona (si dejó sus datos) y, si el chatbot hizo una pregunta, qué
    espera y qué consulta la originó.

    Invariante (igual al CHECK de la tabla conversaciones): sin pregunta pendiente
    no se guardan temas ni texto pendientes. Por eso la pregunta se registra y se
    resuelve con los métodos, no asignando los campos por separado.
    """

    id: int
    convocatoria_id: int | None = None
    perfil: str | None = None
    pendiente: Pendiente | None = None
    temas_pendientes: list[str] = field(default_factory=list)
    texto_pendiente: str | None = None
    canal: Canal = "web"
    # Sesión del navegador o número de WhatsApp (en formato +591…).
    identificador: str | None = None
    interesado_id: int | None = None
    # Mensajes ya respondidos en el contexto actual (se reinicia con olvidar_contexto).
    mensajes_en_contexto: int = 0

    def __post_init__(self) -> None:
        if self.pendiente is None and (self.temas_pendientes or self.texto_pendiente):
            raise ValueError(
                "Una conversación sin pregunta pendiente no guarda temas ni texto pendientes."
            )

    def preguntar(self, pendiente: Pendiente, temas: list[str], texto: str | None = None) -> None:
        """El chatbot hizo una pregunta; recuerda qué consulta debe retomar."""
        self.pendiente = pendiente
        self.temas_pendientes = list(temas)
        self.texto_pendiente = texto

    def resolver_pendiente(self) -> tuple[list[str], str | None]:
        """Cierra la pregunta pendiente y devuelve los temas y el texto que esperaban."""
        temas, texto = self.temas_pendientes, self.texto_pendiente
        self.pendiente = None
        self.temas_pendientes = []
        self.texto_pendiente = None
        return temas, texto

    def olvidar_contexto(self) -> None:
        """Pasada la VIGENCIA_CONTEXTO sin mensajes, se olvidan el programa, el perfil y
        la pregunta pendiente. Se conserva a la persona (interesado_id): sus datos de
        contacto tienen su propio plazo de retención."""
        self.convocatoria_id = None
        self.perfil = None
        self.mensajes_en_contexto = 0
        self.resolver_pendiente()

    def contar_mensaje(self) -> None:
        self.mensajes_en_contexto += 1

    def alcanzo_limite(self) -> bool:
        return self.mensajes_en_contexto >= LIMITE_MENSAJES

    def identificar(self, interesado_id: int) -> None:
        """La persona dejó sus datos: las consultas siguientes ya no los vuelven a pedir."""
        self.interesado_id = interesado_id

    def telefono_del_canal(self) -> str | None:
        """En WhatsApp, el identificador ya es el número de la persona."""
        if self.canal == "whatsapp" and self.identificador and self.identificador.startswith("+"):
            return self.identificador
        return None
