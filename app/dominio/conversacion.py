"""La conversación con un interesado y lo que recuerda entre mensajes."""

from dataclasses import dataclass, field
from typing import Literal

# convocatoria: eligió entre varios programas · perfil: cómo se inscribe ·
# datos_contacto: el chatbot pidió nombre y celular para derivar o avisar.
Pendiente = Literal["convocatoria", "perfil", "datos_contacto"]
Canal = Literal["web", "whatsapp"]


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

    def identificar(self, interesado_id: int) -> None:
        """La persona dejó sus datos: las consultas siguientes ya no los vuelven a pedir."""
        self.interesado_id = interesado_id

    def telefono_del_canal(self) -> str | None:
        """En WhatsApp, el identificador ya es el número de la persona."""
        if self.canal == "whatsapp" and self.identificador and self.identificador.startswith("+"):
            return self.identificador
        return None
