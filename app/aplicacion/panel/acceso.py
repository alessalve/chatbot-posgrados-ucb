"""Casos de uso del acceso al panel: ingresar, sesión, salir, activar la cuenta y
restablecer la contraseña.

Tokens: se generan con `secrets` (32 bytes aleatorios) y a la base solo llega su
huella SHA-256. Si alguien copiara la tabla `sesiones` o `tokens_acceso`, no podría
usar ninguna sesión ni ningún enlace.
"""

import hashlib
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.aplicacion.errores import CorreoNoDisponible
from app.aplicacion.panel.intentos import LimiteDeIntentos
from app.aplicacion.panel.puertos import (
    Correo,
    HashContrasenas,
    NuevaUnidadAcceso,
    Reloj,
    UnidadDeTrabajoAcceso,
)
from app.dominio.errores import CredencialesInvalidas, DemasiadosIntentos, ReglaIncumplida
from app.dominio.seguridad import (
    DURACION_SESION,
    VIGENCIA_POR_FINALIDAD,
    Finalidad,
    Usuario,
    validar_contrasena,
)

registro = logging.getLogger(__name__)

# Marcar cada solicitud como «último uso» sería una escritura por clic; basta con
# hacerlo una vez por minuto para medir los 30 minutos de inactividad.
REFRESCO_DE_USO = timedelta(minutes=1)

ENLACE_INVALIDO = "El enlace venció o ya se usó. Pide uno nuevo al administrador o con «¿Olvidaste tu contraseña?»."


def huella(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def nuevo_token() -> tuple[str, str]:
    """(token en claro para el navegador o el correo, huella para la base)."""
    claro = secrets.token_urlsafe(32)
    return claro, huella(claro)


@dataclass(frozen=True)
class SesionIniciada:
    token: str
    expira_en: datetime


@dataclass(frozen=True)
class EstadoEnlace:
    nombre: str
    correo: str
    finalidad: Finalidad


class Enlaces:
    """Emite y envía los enlaces de un solo uso. Lo usan el acceso y la gestión de usuarios."""

    def __init__(self, correo: Correo, reloj: Reloj, url_publica: str):
        self.correo = correo
        self.reloj = reloj
        self.url_publica = url_publica

    def emitir(self, unidad: UnidadDeTrabajoAcceso, usuario_id: int, finalidad: Finalidad) -> str:
        """Crea el enlace dentro de la transacción y anula los anteriores sin usar."""
        ahora = self.reloj.ahora()
        token, huella_token = nuevo_token()
        unidad.enlaces.anular_pendientes(usuario_id)
        unidad.enlaces.crear(usuario_id, huella_token, finalidad, ahora,
                             ahora + VIGENCIA_POR_FINALIDAD[finalidad])
        return token

    def enviar(self, nombre: str, destinatario: str, token: str, finalidad: Finalidad) -> None:
        """Se llama después de confirmar la transacción: si el correo saliera antes y la
        transacción fallara, la persona recibiría un enlace que no existe."""
        enlace = f"{self.url_publica}/panel/acceso/{token}"
        if finalidad == "activar_cuenta":
            asunto = "Activa tu acceso al panel de posgrados"
            cuerpo = (
                f"Hola, {nombre}:\n\n"
                "Se te dio acceso al panel administrativo del chatbot de posgrados del "
                "Departamento de Ingeniería y Ciencias Exactas de la UCB.\n\n"
                f"Para definir tu contraseña, abre este enlace:\n{enlace}\n\n"
                "El enlace se puede usar una sola vez y vence en 48 horas.\n"
                "Si no esperabas este correo, ignóralo."
            )
        else:
            asunto = "Restablece tu contraseña del panel de posgrados"
            cuerpo = (
                f"Hola, {nombre}:\n\n"
                "Recibimos un pedido para restablecer tu contraseña del panel de posgrados.\n\n"
                f"Para elegir una nueva, abre este enlace:\n{enlace}\n\n"
                "El enlace se puede usar una sola vez y vence en 1 hora.\n"
                "Si no lo pediste, ignora este correo: tu contraseña no cambia."
            )
        self.correo.enviar(destinatario, asunto, cuerpo)


class ServiciosAcceso:
    def __init__(
        self,
        nueva_unidad: NuevaUnidadAcceso,
        hashes: HashContrasenas,
        reloj: Reloj,
        enlaces: Enlaces,
        intentos_por_correo: LimiteDeIntentos,
        intentos_por_ip: LimiteDeIntentos,
        pedidos_de_restablecimiento: LimiteDeIntentos,
    ):
        self.nueva_unidad = nueva_unidad
        self.hashes = hashes
        self.reloj = reloj
        self.enlaces = enlaces
        self.intentos_por_correo = intentos_por_correo
        self.intentos_por_ip = intentos_por_ip
        self.pedidos_de_restablecimiento = pedidos_de_restablecimiento
        # Si el correo no existe, se verifica igual contra este hash: la respuesta tarda
        # lo mismo y no se puede saber, midiendo tiempos, quién tiene cuenta.
        self._hash_simulado = hashes.calcular(secrets.token_urlsafe(16))

    # --- Ingreso y sesión -----------------------------------------------------------------

    def ingresar(self, correo: str, contrasena: str, ip: str) -> SesionIniciada:
        correo = correo.strip().lower()
        clave_correo, clave_ip = f"correo:{correo}", f"ip:{ip}"
        self.intentos_por_correo.exigir_disponible(clave_correo)
        self.intentos_por_ip.exigir_disponible(clave_ip)

        with self.nueva_unidad() as unidad:
            cuenta = unidad.cuentas.buscar_por_correo(correo)
            hash_guardado = cuenta.hash_contrasena if cuenta and cuenta.hash_contrasena else None
            coincide = self.hashes.verificar(hash_guardado or self._hash_simulado, contrasena)
            if not (cuenta and cuenta.activo and hash_guardado and coincide):
                self.intentos_por_correo.registrar_fallo(clave_correo)
                self.intentos_por_ip.registrar_fallo(clave_ip)
                raise CredencialesInvalidas()

            ahora = self.reloj.ahora()
            if self.hashes.necesita_actualizarse(hash_guardado):
                unidad.cuentas.guardar_contrasena(cuenta.id, self.hashes.calcular(contrasena))
            unidad.cuentas.registrar_acceso(cuenta.id, ahora)
            token, huella_token = nuevo_token()
            expira_en = ahora + DURACION_SESION
            unidad.sesiones.crear(cuenta.id, huella_token, ahora, expira_en)
            unidad.confirmar()

        self.intentos_por_correo.olvidar(clave_correo)
        return SesionIniciada(token, expira_en)

    def usuario_de_la_sesion(self, token: str | None) -> Usuario | None:
        """El usuario si la sesión sigue vigente; None si no hay, venció o fue revocada."""
        if not token:
            return None
        huella_token = huella(token)
        ahora = self.reloj.ahora()
        with self.nueva_unidad() as unidad:
            sesion = unidad.sesiones.buscar(huella_token)
            if sesion is None or not sesion.vigente(ahora):
                return None
            usuario = unidad.cuentas.cargar_usuario(sesion.usuario_id)
            if usuario is None:  # la cuenta se desactivó
                return None
            if sesion.ultimo_uso_en is None or ahora - sesion.ultimo_uso_en >= REFRESCO_DE_USO:
                unidad.sesiones.marcar_uso(huella_token, ahora)
                unidad.confirmar()
            return usuario

    def salir(self, token: str | None) -> None:
        if not token:
            return
        with self.nueva_unidad() as unidad:
            unidad.sesiones.revocar(huella(token), self.reloj.ahora())
            unidad.confirmar()

    # --- Enlaces de un solo uso -------------------------------------------------------------

    def revisar_enlace(self, token: str) -> EstadoEnlace | None:
        with self.nueva_unidad() as unidad:
            enlace = unidad.enlaces.buscar(huella(token))
            if enlace is None or not enlace.vigente(self.reloj.ahora()):
                return None
            cuenta = unidad.cuentas.buscar(enlace.usuario_id)
            if cuenta is None or not cuenta.activo or not cuenta.correo:
                return None
            return EstadoEnlace(cuenta.nombre, cuenta.correo, enlace.finalidad)

    def definir_contrasena(self, token: str, contrasena: str, repeticion: str) -> str:
        """Activa la cuenta o restablece la contraseña. Devuelve el correo de la cuenta."""
        huella_token = huella(token)
        with self.nueva_unidad() as unidad:
            ahora = self.reloj.ahora()
            enlace = unidad.enlaces.buscar(huella_token)
            if enlace is None or not enlace.vigente(ahora):
                raise ReglaIncumplida(ENLACE_INVALIDO)
            cuenta = unidad.cuentas.buscar(enlace.usuario_id)
            if cuenta is None or not cuenta.activo or not cuenta.correo:
                raise ReglaIncumplida(ENLACE_INVALIDO)
            validar_contrasena(contrasena, repeticion, cuenta.correo)
            unidad.cuentas.guardar_contrasena(cuenta.id, self.hashes.calcular(contrasena))
            unidad.enlaces.consumir(huella_token, ahora)
            # Con una contraseña nueva, las sesiones abiertas con la anterior dejan de valer
            # (por si alguien más la conocía).
            unidad.sesiones.revocar_todas(cuenta.id, ahora)
            unidad.confirmar()
        self.intentos_por_correo.olvidar(f"correo:{cuenta.correo}")
        return cuenta.correo

    def pedir_restablecimiento(self, correo: str) -> None:
        """Siempre responde igual, exista o no la cuenta, para no revelar quién tiene una.

        Si la cuenta todavía no se activó, se reenvía el enlace de activación."""
        correo = correo.strip().lower()
        clave = f"correo:{correo}"
        try:
            self.pedidos_de_restablecimiento.exigir_disponible(clave)
        except DemasiadosIntentos:
            return  # evita llenar de correos una bandeja; la respuesta no cambia
        self.pedidos_de_restablecimiento.registrar_fallo(clave)

        with self.nueva_unidad() as unidad:
            cuenta = unidad.cuentas.buscar_por_correo(correo)
            if cuenta is None or not cuenta.activo or not cuenta.correo:
                return
            finalidad: Finalidad = "restablecer_contrasena" if cuenta.hash_contrasena else "activar_cuenta"
            token = self.enlaces.emitir(unidad, cuenta.id, finalidad)
            unidad.confirmar()
        try:
            self.enlaces.enviar(cuenta.nombre, cuenta.correo, token, finalidad)
        except CorreoNoDisponible:
            registro.exception("No se pudo enviar el correo de restablecimiento.")
