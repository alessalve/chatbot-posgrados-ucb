"""Reglas de acceso al panel: roles, permisos, alcance, correos, contraseñas y sesiones.

Todo es Python puro: no sabe de cookies, de Argon2 ni de PostgreSQL. Por eso cada
regla se prueba sin base de datos (tests/test_seguridad_dominio.py).
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from app.dominio.errores import NoEncontrado, PermisoDenegado, ReglaIncumplida

Rol = Literal["administrador", "coordinador", "responsable_academico"]

ROLES: dict[Rol, str] = {
    "administrador": "Administrador",
    "coordinador": "Coordinador de posgrado",
    "responsable_academico": "Responsable académico",
}

# Los mismos códigos que la tabla `permisos` (migración 22). Qué rol tiene cada uno
# está en `roles_permisos`: la base es la fuente, el dominio solo los nombra.
Permiso = Literal[
    "gestionar_usuarios",
    "gestionar_asignaciones",
    "gestionar_configuracion",
    "registrar_programa",
    "editar_programa",
    "duplicar_programa",
    "publicar_convocatoria",
    "ver_interesados",
    "editar_interesados",
    "confirmar_inscripciones",
    "enviar_invitaciones",
    "importar_planillas",
]


@dataclass(frozen=True)
class Usuario:
    """La persona que está usando el panel, con lo que puede hacer y sobre qué programas."""

    id: int
    nombre: str
    correo: str
    rol: Rol
    permisos: frozenset[str]
    programas: frozenset[int]  # alcance: vista alcance_programas (migración 23)

    @property
    def nombre_rol(self) -> str:
        return ROLES[self.rol]

    def puede(self, permiso: Permiso) -> bool:
        return permiso in self.permisos

    def exigir_permiso(self, permiso: Permiso) -> None:
        if not self.puede(permiso):
            raise PermisoDenegado("Tu rol no permite realizar esta operación.")

    def exigir_permiso_sobre(self, permiso: Permiso, programa_id: int) -> None:
        """Permiso del rol **y** programa dentro del alcance.

        Si el programa está fuera del alcance, se responde como si no existiera
        (NoEncontrado): así no se revela qué programas hay en otras carreras."""
        self.exigir_permiso(permiso)
        if programa_id not in self.programas:
            raise NoEncontrado("El programa no existe o no está a tu cargo.")


# --- Cuentas ---------------------------------------------------------------------------------

LONGITUD_MAXIMA_NOMBRE = 120


@dataclass(frozen=True)
class DatosCuenta:
    """Lo que el administrador escribe al dar acceso o al editar una cuenta."""

    nombre: str
    correo: str | None
    rol: Rol
    departamento_id: int | None = None
    carrera_id: int | None = None

    def validada(self, dominios_permitidos: frozenset[str], correo_obligatorio: bool) -> "DatosCuenta":
        """Devuelve los datos normalizados o lanza ReglaIncumplida.

        Regla de cargos (migración 23): el coordinador lo es de un departamento y el
        responsable académico, de una carrera. El administrador solo gestiona cuentas."""
        nombre = " ".join(self.nombre.split())
        if not nombre:
            raise ReglaIncumplida("Escribe el nombre de la persona.")
        if len(nombre) > LONGITUD_MAXIMA_NOMBRE:
            raise ReglaIncumplida(f"El nombre puede tener hasta {LONGITUD_MAXIMA_NOMBRE} caracteres.")
        if self.rol not in ROLES:
            raise ReglaIncumplida("Elige un rol válido.")
        correo = (self.correo or "").strip()
        if correo:
            correo = correo_institucional(correo, dominios_permitidos)
        elif correo_obligatorio:
            raise ReglaIncumplida("Escribe el correo institucional: ahí llegará el enlace de activación.")
        departamento_id = self.departamento_id if self.rol == "coordinador" else None
        carrera_id = self.carrera_id if self.rol == "responsable_academico" else None
        if self.rol == "coordinador" and departamento_id is None:
            raise ReglaIncumplida("Elige el departamento que coordina.")
        if self.rol == "responsable_academico" and carrera_id is None:
            raise ReglaIncumplida("Elige la carrera de la que es responsable.")
        return DatosCuenta(nombre, correo or None, self.rol, departamento_id, carrera_id)


# --- Correo institucional --------------------------------------------------------------

FORMA_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def correo_institucional(correo: str, dominios_permitidos: frozenset[str]) -> str:
    """Normaliza el correo (minúsculas, sin espacios) y exige un dominio permitido.

    Decisión del 11/12/2026: solo correos @ucb.edu.bo. El dominio debe coincidir
    exactamente: «ucb.edu.bo.otro.com» o «falso-ucb.edu.bo» no pasan."""
    normalizado = correo.strip().lower()
    if not FORMA_CORREO.match(normalizado):
        raise ReglaIncumplida("Escribe un correo válido, por ejemplo nombre@ucb.edu.bo.")
    dominio = normalizado.rsplit("@", 1)[1]
    if dominio not in dominios_permitidos:
        permitidos = ", ".join(f"@{d}" for d in sorted(dominios_permitidos))
        raise ReglaIncumplida(f"Solo se puede dar acceso a correos institucionales ({permitidos}).")
    return normalizado


# --- Contraseñas (NIST SP 800-63B) ------------------------------------------------------

LONGITUD_MINIMA = 12
# Argon2 procesa la contraseña entera: un límite evita que alguien envíe megabytes
# para hacer trabajar al servidor.
LONGITUD_MAXIMA = 128

# Contraseñas de 12 o más caracteres que aparecen en las listas de contraseñas
# filtradas, más las obvias para este sistema. NIST pide rechazar las conocidas en
# lugar de exigir mayúsculas, números y símbolos.
CONTRASENAS_COMUNES = frozenset({
    "123456789012", "1234567890123", "12345678901234", "123456789abc", "1234567890qwerty",
    "qwertyuiop12", "qwertyuiop123", "qwerty123456", "qwertyuiopasdf", "asdfghjkl123",
    "abc123456789", "abcdefghijkl", "password1234", "password12345", "passwordpassword",
    "iloveyou1234", "contrasena123", "contraseña123", "contrasenaucb", "micontrasena",
    "contrasena1234", "contraseña1234", "administrador", "administrador1", "admin1234567",
    "posgradoucb2026", "posgradosucb", "ucbcochabamba", "ucbcochabamba1", "ucb123456789",
    "bolivia12345", "cochabamba123", "cochabamba2026", "universidad123", "ingenieria123",
})


def _comparable(texto: str) -> str:
    """Minúsculas y sin tildes, para comparar «Contraseña» con «contrasena»."""
    sin_tildes = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in sin_tildes if not unicodedata.combining(c))


def validar_contrasena(contrasena: str, repeticion: str, correo: str) -> None:
    if contrasena != repeticion:
        raise ReglaIncumplida("Las dos contraseñas no coinciden.")
    if len(contrasena) < LONGITUD_MINIMA:
        raise ReglaIncumplida(f"La contraseña debe tener al menos {LONGITUD_MINIMA} caracteres. "
                              "Una frase de varias palabras es fácil de recordar y difícil de adivinar.")
    if len(contrasena) > LONGITUD_MAXIMA:
        raise ReglaIncumplida(f"La contraseña puede tener hasta {LONGITUD_MAXIMA} caracteres.")
    comparable = _comparable(contrasena)
    if comparable in {_comparable(c) for c in CONTRASENAS_COMUNES}:
        raise ReglaIncumplida("Esa contraseña es demasiado común. Elige otra.")
    if len(set(comparable)) <= 3:
        raise ReglaIncumplida("La contraseña repite muy pocos caracteres distintos. Elige otra.")
    usuario_correo = _comparable(correo.split("@", 1)[0])
    if len(usuario_correo) >= 4 and usuario_correo in comparable:
        raise ReglaIncumplida("La contraseña no debe contener tu correo.")


# --- Sesiones y enlaces de un solo uso ------------------------------------------------------

DURACION_SESION = timedelta(hours=8)  # una jornada de trabajo
INACTIVIDAD_MAXIMA = timedelta(minutes=30)  # una computadora olvidada abierta
VIGENCIA_ACTIVACION = timedelta(hours=48)  # da tiempo de leer el correo
VIGENCIA_RESTABLECIMIENTO = timedelta(hours=1)  # quien lo pide lo usa de inmediato

Finalidad = Literal["activar_cuenta", "restablecer_contrasena"]

VIGENCIA_POR_FINALIDAD: dict[Finalidad, timedelta] = {
    "activar_cuenta": VIGENCIA_ACTIVACION,
    "restablecer_contrasena": VIGENCIA_RESTABLECIMIENTO,
}


@dataclass(frozen=True)
class SesionGuardada:
    usuario_id: int
    creada_en: datetime
    expira_en: datetime
    ultimo_uso_en: datetime | None
    revocada: bool

    def vigente(self, ahora: datetime) -> bool:
        ultimo_uso = self.ultimo_uso_en or self.creada_en
        return (
            not self.revocada
            and ahora < self.expira_en
            and ahora - ultimo_uso < INACTIVIDAD_MAXIMA
        )


@dataclass(frozen=True)
class EnlaceGuardado:
    """Un enlace de activación o de restablecimiento, tal como está en la base."""

    usuario_id: int
    finalidad: Finalidad
    expira_en: datetime
    usado: bool

    def vigente(self, ahora: datetime) -> bool:
        return not self.usado and ahora < self.expira_en
