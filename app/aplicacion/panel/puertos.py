"""Puertos de los casos de uso del panel.

Los del chat están en app/aplicacion/puertos.py; estos se separan porque cambian
por otras razones (escrituras, sesiones, correo, planillas). Cada etapa del panel
agrega aquí solo los puertos que usa.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from types import TracebackType
from typing import Protocol, Self

from app.dominio.seguridad import EnlaceGuardado, Finalidad, Rol, SesionGuardada, Usuario


class UnidadDeTrabajo(Protocol):
    """Una transacción: los cambios de varios repositorios se guardan juntos o
    no se guarda ninguno.

    Uso en un caso de uso:

        with unidad:
            ...                 # leer, validar con el dominio, guardar
            unidad.confirmar()  # sin esta llamada, todo se revierte

    Se revierte si el bloque lanza un error o si termina sin `confirmar()`. Así,
    olvidarse de confirmar deja la base como estaba, nunca a medias.
    """

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        tipo: type[BaseException] | None,
        error: BaseException | None,
        traza: TracebackType | None,
    ) -> None: ...

    def confirmar(self) -> None: ...


# --- Servicios técnicos ------------------------------------------------------------------


class Reloj(Protocol):
    """La hora actual. Las pruebas usan un reloj fijo para simular el paso del tiempo."""

    def ahora(self) -> datetime: ...


class HashContrasenas(Protocol):
    """Argon2id en producción. Nunca se guarda ni se registra una contraseña en claro."""

    def calcular(self, contrasena: str) -> str: ...

    def verificar(self, hash_guardado: str, contrasena: str) -> bool: ...

    def necesita_actualizarse(self, hash_guardado: str) -> bool:
        """True si el hash se calculó con parámetros más débiles que los actuales."""
        ...


class Correo(Protocol):
    def enviar(self, destinatario: str, asunto: str, cuerpo: str) -> None: ...


# --- Modelos de lectura del acceso ------------------------------------------------------------


@dataclass(frozen=True)
class CuentaConClave:
    """Lo necesario para comprobar un ingreso."""

    id: int
    nombre: str
    correo: str | None
    hash_contrasena: str | None
    activo: bool


@dataclass(frozen=True)
class Cuenta:
    """Una cuenta del panel, como la ve el administrador."""

    id: int
    nombre: str
    correo: str | None
    rol: Rol
    activo: bool
    tiene_contrasena: bool
    departamento_id: int | None  # si es coordinador
    carrera_id: int | None  # si es responsable académico
    responsabilidad: str  # «Ingeniería y Ciencias Exactas», «Ingeniería de Sistemas»…
    ultimo_acceso_en: datetime | None

    @property
    def estado(self) -> str:
        if not self.activo:
            return "Desactivada"
        if self.tiene_contrasena:
            return "Activa"
        return "Invitación pendiente" if self.correo else "Sin acceso"


@dataclass(frozen=True)
class Unidad:
    """Un departamento o una carrera, para elegir de qué es responsable una persona."""

    id: int
    nombre: str
    responsable_id: int | None
    responsable: str | None


# --- Repositorios del acceso -----------------------------------------------------------------


class RepositorioCuentas(Protocol):
    def buscar_por_correo(self, correo: str) -> CuentaConClave | None: ...

    def buscar(self, usuario_id: int) -> Cuenta | None: ...

    def listar(self) -> list[Cuenta]: ...

    def existe_correo(self, correo: str, salvo_id: int | None = None) -> bool: ...

    def contar_administradores_activos(self, salvo_id: int | None = None) -> int: ...

    def crear(self, nombre: str, correo: str, rol: Rol) -> int: ...

    def actualizar(self, usuario_id: int, nombre: str, correo: str | None, rol: Rol) -> None: ...

    def cambiar_estado(self, usuario_id: int, activo: bool) -> None: ...

    def guardar_contrasena(self, usuario_id: int, hash_contrasena: str) -> None: ...

    def registrar_acceso(self, usuario_id: int, ahora: datetime) -> None: ...

    def cargar_usuario(self, usuario_id: int) -> Usuario | None:
        """El usuario activo con sus permisos y su alcance; None si está desactivado."""
        ...


class RepositorioOrganizacion(Protocol):
    """Quién es coordinador de cada departamento y responsable de cada carrera."""

    def departamentos(self) -> list[Unidad]: ...

    def carreras(self) -> list[Unidad]: ...

    def nombrar_coordinador(self, departamento_id: int, usuario_id: int) -> None: ...

    def nombrar_responsable(self, carrera_id: int, usuario_id: int) -> None: ...

    def quitar_cargos(self, usuario_id: int) -> None:
        """Deja de ser coordinador de un departamento o responsable de una carrera."""
        ...

    def quitar_asignaciones(self, usuario_id: int) -> None:
        """Deja de ser responsable de los programas que tenía asignados uno por uno."""
        ...


class RepositorioSesiones(Protocol):
    def crear(self, usuario_id: int, huella: str, creada_en: datetime, expira_en: datetime) -> None: ...

    def buscar(self, huella: str) -> SesionGuardada | None: ...

    def marcar_uso(self, huella: str, ahora: datetime) -> None: ...

    def revocar(self, huella: str, ahora: datetime) -> None: ...

    def revocar_todas(self, usuario_id: int, ahora: datetime) -> None: ...


class RepositorioEnlaces(Protocol):
    """Enlaces de un solo uso (tabla tokens_acceso). Solo se guarda la huella SHA-256."""

    def crear(self, usuario_id: int, huella: str, finalidad: Finalidad,
              creado_en: datetime, expira_en: datetime) -> None: ...

    def buscar(self, huella: str) -> EnlaceGuardado | None: ...

    def consumir(self, huella: str, ahora: datetime) -> None: ...

    def anular_pendientes(self, usuario_id: int) -> None:
        """Borra los enlaces sin usar de la persona: al emitir uno nuevo, los viejos dejan de servir."""
        ...


class UnidadDeTrabajoAcceso(UnidadDeTrabajo, Protocol):
    cuentas: RepositorioCuentas
    organizacion: RepositorioOrganizacion
    sesiones: RepositorioSesiones
    enlaces: RepositorioEnlaces


NuevaUnidadAcceso = Callable[[], UnidadDeTrabajoAcceso]
