import os
import secrets
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

import psycopg
from dotenv import dotenv_values
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.adaptadores.busqueda_semantica import BusquedaSemantica
from app.adaptadores.clasificador_temas import ClasificadorTemasEmbeddings
from app.adaptadores.ollama import OllamaAcademico
from app.adaptadores.postgres import CatalogoPostgres
from app.adaptadores.postgres_conversaciones import RegistroConversacionesPostgres
from app.consultas import (
    BusquedaNoDisponible,
    GeneracionNoDisponible,
    RespuestaConsulta,
    TemaConsulta,
    atender_consulta,
    atender_consulta_academica,
    atender_inscripcion,
)
from app.conversacion import EJEMPLOS_TEMAS, ServiciosChat, atender_mensaje

raiz = Path(__file__).resolve().parent.parent
config = {**dotenv_values(raiz / ".env"), **os.environ}


def activado(nombre: str) -> bool:
    return (config.get(nombre) or "").strip().lower() in ("1", "true", "si", "sí")


# Con PILOTO_PUBLICO=true (al exponer la API con un túnel) se ocultan la
# documentación interactiva y el endpoint de diagnóstico /consultas: solo quedan
# la página de prueba y el chat, que exigen la clave.
piloto_publico = activado("PILOTO_PUBLICO")
clave_prueba = (config.get("CLAVE_PRUEBA") or "").strip()

app = FastAPI(
    title="Chatbot de Posgrados UCB",
    docs_url=None if piloto_publico else "/docs",
    redoc_url=None,
    openapi_url=None if piloto_publico else "/openapi.json",
)


# --- Composición: adaptadores concretos ------------------------------------------


def conectar_postgres() -> psycopg.Connection:
    return psycopg.connect(
        host=config.get("POSTGRES_HOST", "127.0.0.1"),
        port=config.get("POSTGRES_PORT", "5432"),
        dbname=config["POSTGRES_DB"],
        user=config["POSTGRES_USER"],
        password=config["POSTGRES_PASSWORD"],
        connect_timeout=5,
    )


url_ollama = config.get("OLLAMA_URL") or "http://127.0.0.1:11434"
catalogo = CatalogoPostgres(conectar_postgres)
generador = OllamaAcademico(url_ollama, config.get("OLLAMA_MODELO") or "qwen3.5:4b")
buscador_academico = BusquedaSemantica(
    url_ollama, config.get("OLLAMA_MODELO_EMBEDDINGS") or "embeddinggemma"
)
# Las escalas de similitud dependen del modelo de embeddings: si se cambia el
# modelo, hay que recalibrar ambos umbrales con los scripts de evaluacion/.
umbral_similitud = float(config.get("RAG_UMBRAL_SIMILITUD") or "0.20")
maximo_fichas = int(config.get("RAG_MAXIMO_FICHAS") or "3")
umbral_tema = float(config.get("CHAT_UMBRAL_TEMA") or "0.70")

registro = RegistroConversacionesPostgres(conectar_postgres)
servicios_chat = ServiciosChat(
    registro=registro,
    catalogo=catalogo,
    clasificador=ClasificadorTemasEmbeddings(buscador_academico.vectorizar, EJEMPLOS_TEMAS),
    buscador=buscador_academico,
    generador=generador,
    umbral_tema=umbral_tema,
    umbral_similitud=umbral_similitud,
    maximo_fichas=maximo_fichas,
)


@contextmanager
def servicios_disponibles() -> Iterator[None]:
    """Traduce las caídas de PostgreSQL u Ollama a un 503 con un mensaje claro."""
    try:
        yield
    except psycopg.OperationalError as error:
        raise HTTPException(503, "La base de datos no está disponible.") from error
    except (GeneracionNoDisponible, BusquedaNoDisponible) as error:
        raise HTTPException(503, "El servicio local de Ollama no pudo responder.") from error


# --- Endpoint de diagnóstico por tema --------------------------------------------


class SolicitudConsulta(BaseModel):
    convocatoria_id: int = Field(gt=0)
    tema: TemaConsulta
    plan_pago: str = Field(default="Regular", min_length=1)


class SolicitudModulo(BaseModel):
    convocatoria_id: int = Field(gt=0)
    tema: Literal["modulo"]
    modulo_orden: int | None = Field(default=None, gt=0)
    pregunta: str = Field(min_length=1)


class SolicitudInscripcion(BaseModel):
    convocatoria_id: int = Field(gt=0)
    tema: Literal["inscripcion"]
    # Código del perfil, por ejemplo "titulacion_diplomado". Sin perfil, el chatbot
    # pregunta cómo se inscribe la persona. Los perfiles válidos están en la base.
    perfil: str | None = None


# El campo «tema» decide qué modelo valida la solicitud, así un error de validación
# muestra solo los campos del tema enviado.
Solicitud = Annotated[
    SolicitudConsulta | SolicitudModulo | SolicitudInscripcion,
    Field(discriminator="tema"),
]

diagnostico = APIRouter()


@diagnostico.post("/consultas")
def consultar(solicitud: Solicitud) -> RespuestaConsulta:
    with servicios_disponibles():
        if isinstance(solicitud, SolicitudInscripcion):
            perfil = solicitud.perfil.strip() if solicitud.perfil else None
            respuesta = atender_inscripcion(catalogo, solicitud.convocatoria_id, perfil)
        elif isinstance(solicitud, SolicitudModulo):
            respuesta = atender_consulta_academica(
                catalogo,
                generador,
                solicitud.convocatoria_id,
                solicitud.modulo_orden,
                solicitud.pregunta,
                buscador=buscador_academico,
                umbral_similitud=umbral_similitud,
                maximo_fichas=maximo_fichas,
            )
        else:
            respuesta = atender_consulta(
                catalogo,
                solicitud.convocatoria_id,
                solicitud.tema,
                solicitud.plan_pago.strip(),
            )

    if respuesta is None:
        raise HTTPException(status_code=404, detail="Convocatoria no encontrada.")
    return respuesta


if not piloto_publico:
    app.include_router(diagnostico)


# --- Chat en lenguaje natural (página de prueba) ---------------------------------


def verificar_clave(x_clave_prueba: Annotated[str | None, Header()] = None) -> None:
    if not clave_prueba:
        raise HTTPException(503, "Configura CLAVE_PRUEBA en .env para usar el chat.")
    if not x_clave_prueba or not secrets.compare_digest(
        x_clave_prueba.encode(), clave_prueba.encode()
    ):
        raise HTTPException(401, "Clave de acceso incorrecta.")


class Limitador:
    """Ollama atiende una generación a la vez. Se acepta un mensaje en curso por
    sesión y un máximo de mensajes simultáneos, para que la espera no crezca sin fin."""

    def __init__(self, maximo_simultaneos: int):
        self.maximo = maximo_simultaneos
        self.en_curso: set[str] = set()
        self.candado = threading.Lock()

    @contextmanager
    def turno(self, sesion: str) -> Iterator[None]:
        with self.candado:
            if sesion in self.en_curso:
                raise HTTPException(429, "Espera la respuesta a tu mensaje anterior.")
            if len(self.en_curso) >= self.maximo:
                raise HTTPException(
                    429, "El chatbot está atendiendo otras consultas. Intenta en un momento."
                )
            self.en_curso.add(sesion)
        try:
            yield
        finally:
            with self.candado:
                self.en_curso.discard(sesion)


limitador = Limitador(int(config.get("CHAT_MAXIMO_SIMULTANEOS") or "3"))
Sesion = Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{8,64}$")]


class SolicitudMensaje(BaseModel):
    sesion: Sesion
    texto: str = Field(min_length=1, max_length=500)


class RespuestaMensaje(BaseModel):
    mensaje_id: int
    estado: str
    respuesta: str


class SolicitudValoracion(BaseModel):
    sesion: Sesion
    mensaje_id: int = Field(gt=0)
    valoracion: Literal["correcta", "incorrecta"]
    comentario: str | None = Field(default=None, max_length=500)


@app.post("/chat/mensajes", dependencies=[Depends(verificar_clave)])
def enviar_mensaje(solicitud: SolicitudMensaje) -> RespuestaMensaje:
    with limitador.turno(solicitud.sesion), servicios_disponibles():
        respuesta = atender_mensaje(servicios_chat, "web", solicitud.sesion, solicitud.texto)
    return RespuestaMensaje(
        mensaje_id=respuesta.mensaje_id, estado=respuesta.estado, respuesta=respuesta.respuesta
    )


@app.post("/chat/valoraciones", status_code=204, dependencies=[Depends(verificar_clave)])
def valorar_respuesta(solicitud: SolicitudValoracion) -> None:
    comentario = (solicitud.comentario or "").strip() or None
    with servicios_disponibles():
        guardada = registro.valorar(
            "web", solicitud.sesion, solicitud.mensaje_id, solicitud.valoracion, comentario
        )
    if not guardada:
        raise HTTPException(404, "No se encontró esa respuesta en tu conversación.")


@app.get("/prueba", include_in_schema=False)
def pagina_prueba() -> FileResponse:
    return FileResponse(Path(__file__).parent / "web" / "prueba.html")


@app.get("/", include_in_schema=False)
def inicio() -> RedirectResponse:
    return RedirectResponse("/prueba")
