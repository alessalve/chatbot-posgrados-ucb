"""Lectura de la configuración desde .env y las variables de entorno."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

RAIZ = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Configuracion:
    postgres_host: str
    postgres_puerto: str
    postgres_base: str
    # Dueño del esquema: lo usa scripts/migrar.py para crear y modificar tablas.
    postgres_usuario: str
    postgres_contrasena: str
    # Usuario de la aplicación, con permisos mínimos (migración 08). Si no se define,
    # la aplicación usa el dueño del esquema.
    postgres_usuario_app: str
    postgres_contrasena_app: str
    ollama_url: str
    ollama_modelo: str
    ollama_modelo_embeddings: str
    # Las escalas de similitud dependen del modelo de embeddings: si se cambia el
    # modelo, hay que recalibrar ambos umbrales con los scripts de evaluacion/.
    umbral_similitud: float
    maximo_fichas: int
    umbral_tema: float
    # Rendimiento (ver aplicacion/chat/turnos.py y adaptadores/salida/ollama/).
    maximo_simultaneos: int  # mensajes en curso a la vez, de conversaciones distintas
    espera_maxima: float  # segundos que un mensaje espera turno antes de rechazarse
    generaciones_simultaneas: int  # respuestas de Qwen a la vez (1 con una GPU de 4 GB)
    ollama_keep_alive: str  # cuánto tiempo Ollama mantiene los modelos cargados
    ollama_num_ctx: int  # ventana de contexto de Qwen
    precalentar: bool  # cargar modelos y vectores al arrancar el servidor
    clave_prueba: str
    # Con PILOTO_PUBLICO=true (al exponer la API con un túnel) se ocultan la
    # documentación interactiva y el endpoint de diagnóstico /consultas.
    piloto_publico: bool
    # Archivos que sirve la API (guía de titulación, brochures): carpeta local fuera
    # del repositorio y dirección con la que el chat arma los enlaces.
    almacenamiento: Path
    url_publica: str
    archivos_tamano_maximo: int  # bytes; los archivos que se suben desde el panel (etapa 6)
    # Panel: dominios de correo a los que se puede dar acceso (decisión del 11/12/2026:
    # solo ucb.edu.bo) y servidor de correo para los enlaces de activación. Sin
    # SMTP_SERVIDOR, los correos se escriben en la consola (solo para desarrollo).
    panel_dominios_correo: frozenset[str]
    smtp_servidor: str
    smtp_puerto: int
    smtp_usuario: str
    smtp_contrasena: str
    smtp_remitente: str


def cargar_configuracion(raiz: Path = RAIZ) -> Configuracion:
    """Las variables de entorno tienen prioridad sobre el archivo .env."""
    valores = {**dotenv_values(raiz / ".env"), **os.environ}

    def texto(nombre: str, predeterminado: str) -> str:
        return (valores.get(nombre) or "").strip() or predeterminado

    def activado(nombre: str, predeterminado: str) -> bool:
        return texto(nombre, predeterminado).lower() in ("1", "true", "si", "sí")

    def obligatorio(nombre: str) -> str:
        valor = (valores.get(nombre) or "").strip()
        if not valor:
            raise RuntimeError(f"Falta {nombre} en .env (ver .env.example).")
        return valor

    return Configuracion(
        postgres_host=texto("POSTGRES_HOST", "127.0.0.1"),
        postgres_puerto=texto("POSTGRES_PORT", "5432"),
        postgres_base=obligatorio("POSTGRES_DB"),
        postgres_usuario=obligatorio("POSTGRES_USER"),
        postgres_contrasena=obligatorio("POSTGRES_PASSWORD"),
        postgres_usuario_app=texto("POSTGRES_APP_USER", ""),
        postgres_contrasena_app=texto("POSTGRES_APP_PASSWORD", ""),
        ollama_url=texto("OLLAMA_URL", "http://127.0.0.1:11434"),
        ollama_modelo=texto("OLLAMA_MODELO", "qwen3.5:4b"),
        ollama_modelo_embeddings=texto("OLLAMA_MODELO_EMBEDDINGS", "embeddinggemma"),
        umbral_similitud=float(texto("RAG_UMBRAL_SIMILITUD", "0.30")),
        maximo_fichas=int(texto("RAG_MAXIMO_FICHAS", "2")),
        umbral_tema=float(texto("CHAT_UMBRAL_TEMA", "0.70")),
        maximo_simultaneos=int(texto("CHAT_MAXIMO_SIMULTANEOS", "10")),
        espera_maxima=float(texto("CHAT_ESPERA_MAXIMA", "60")),
        generaciones_simultaneas=int(texto("OLLAMA_GENERACIONES_SIMULTANEAS", "1")),
        ollama_keep_alive=texto("OLLAMA_KEEP_ALIVE", "2h"),
        ollama_num_ctx=int(texto("OLLAMA_NUM_CTX", "2048")),
        precalentar=activado("PRECALENTAR", "true"),
        clave_prueba=texto("CLAVE_PRUEBA", ""),
        piloto_publico=activado("PILOTO_PUBLICO", "false"),
        almacenamiento=raiz / texto("ALMACENAMIENTO", "almacenamiento"),  # relativo a la raíz
        url_publica=texto("URL_PUBLICA", "http://127.0.0.1:8000").rstrip("/"),
        archivos_tamano_maximo=int(float(texto("ARCHIVOS_TAMANO_MAXIMO_MB", "10")) * 1024 * 1024),
        panel_dominios_correo=frozenset(
            dominio.strip().lower().lstrip("@")
            for dominio in texto("PANEL_DOMINIOS_CORREO", "ucb.edu.bo").split(",")
            if dominio.strip()
        ),
        smtp_servidor=texto("SMTP_SERVIDOR", ""),
        smtp_puerto=int(texto("SMTP_PUERTO", "587")),
        smtp_usuario=texto("SMTP_USUARIO", ""),
        smtp_contrasena=texto("SMTP_CONTRASENA", ""),
        smtp_remitente=texto("SMTP_REMITENTE", ""),
    )
