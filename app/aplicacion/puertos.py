"""Puertos secundarios: lo que los casos de uso necesitan del exterior.

Cada puerto es un Protocol pequeño, pensado para el caso de uso que lo usa
(segregación de interfaces). Los adaptadores de app/adaptadores/salida/ los
implementan sin heredar de ellos; las pruebas los reemplazan por dobles en memoria.
"""

from typing import Literal, Protocol

from app.aplicacion.modelos import (
    Candidato,
    ConvocatoriaVigente,
    DatosConsulta,
    DatosInscripcion,
    DatosTitulacion,
    FichaConvocatoria,
)
from app.dominio.contacto import Contacto
from app.dominio.academico import DatosModulo, RedaccionAcademica
from app.dominio.conversacion import Conversacion
from app.dominio.inscripcion import PerfilPostulante
from app.dominio.oferta import EstadoOferta

# --- Catálogo (PostgreSQL) ---------------------------------------------------------


class CatalogoOferta(Protocol):
    """Convocatorias vigentes y su ficha completa (fechas, módulos, planes, cuentas)."""

    def listar_vigentes(self) -> list[ConvocatoriaVigente]: ...

    def buscar_ficha(self, convocatoria_id: int) -> FichaConvocatoria | None: ...

    def contacto_general(self) -> Contacto | None:
        """A quién remitir cuando todavía no hay un programa elegido."""
        ...


class CatalogoConsultas(Protocol):
    """Fecha de inicio y pago inicial de un plan (endpoint de diagnóstico)."""

    def buscar(self, convocatoria_id: int, plan_pago: str | None) -> DatosConsulta | None: ...


class CatalogoInscripcion(Protocol):
    def listar_perfiles(self, convocatoria_id: int) -> list[PerfilPostulante]: ...

    def buscar_inscripcion(self, convocatoria_id: int) -> DatosInscripcion | None: ...

    def buscar_titulacion(self) -> DatosTitulacion: ...


class CatalogoArchivos(Protocol):
    def buscar_archivo(self, archivo_id: int) -> tuple[str, str, str] | None:
        """(nombre_archivo, tipo_mime, ruta_almacenamiento) de un archivo público vigente."""
        ...


class CatalogoAcademico(Protocol):
    def estado_convocatoria(self, convocatoria_id: int) -> EstadoOferta | None: ...

    def buscar_modulo(self, convocatoria_id: int, orden: int) -> DatosModulo | None: ...

    def listar_modulos(self, convocatoria_id: int) -> list[DatosModulo]: ...


# --- Conversaciones (PostgreSQL) -----------------------------------------------------


class RegistroConversaciones(Protocol):
    def abrir(self, canal: str, identificador: str) -> Conversacion: ...

    def actualizar(self, conversacion: Conversacion) -> None: ...

    def guardar_mensaje(
        self,
        conversacion_id: int,
        direccion: Literal["entrante", "saliente"],
        texto: str,
        *,
        convocatoria_id: int | None = None,
        temas: list[str] | None = None,
        estado_respuesta: str | None = None,
        duracion_ms: int | None = None,
    ) -> int: ...

    def valorar(
        self,
        canal: str,
        identificador: str,
        mensaje_id: int,
        valoracion: Literal["correcta", "incorrecta"],
        comentario: str | None,
    ) -> bool: ...


class RegistroInteresados(Protocol):
    """Personas que dejaron sus datos, su interés y las consultas derivadas a una persona."""

    def guardar_contacto(self, nombres: str, telefono: str, canal: str) -> int: ...

    def registrar_interes(
        self,
        interesado_id: int,
        convocatoria_id: int,
        perfil: str | None,
        momento: Literal["actual", "futura"],
    ) -> None: ...

    def crear_consulta(
        self,
        conversacion_id: int,
        mensaje_id: int | None,
        interesado_id: int | None,
        convocatoria_id: int | None,
        pregunta: str,
        contexto: dict,
        motivo: str,
        area: str,
    ) -> int: ...

    def vincular_consultas(self, conversacion_id: int, interesado_id: int) -> int: ...


# --- Modelos de lenguaje (Ollama) ------------------------------------------------------


class BuscadorModulos(Protocol):
    def ordenar(self, pregunta: str, modulos: list[DatosModulo]) -> list[Candidato]: ...


class GeneradorAcademico(Protocol):
    def redactar(self, pregunta: str, fichas: list[DatosModulo]) -> RedaccionAcademica: ...


class ClasificadorTemas(Protocol):
    def puntuar(self, texto: str) -> dict[str, float]:
        """Similitud del texto con cada tema (la mayor entre sus ejemplos)."""
        ...
