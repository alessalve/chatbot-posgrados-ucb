"""Casos de uso de la gestión de cuentas (rol administrador, permiso gestionar_usuarios).

El administrador registra nombre, correo institucional y rol; el sistema envía un
enlace de un solo uso y la persona define su contraseña. Así se comprueba que el
correo es suyo y nadie, ni el administrador, conoce su contraseña.
"""

from dataclasses import dataclass

from app.aplicacion.errores import CorreoNoDisponible
from app.aplicacion.panel.acceso import Enlaces
from app.aplicacion.panel.puertos import (
    Cuenta,
    NuevaUnidadAcceso,
    Reloj,
    Unidad,
    UnidadDeTrabajoAcceso,
)
from app.dominio.errores import NoEncontrado, ReglaIncumplida
from app.dominio.seguridad import DatosCuenta, Usuario

AVISO_SIN_CORREO = (
    "No se pudo enviar el correo. La cuenta quedó guardada: revisa la configuración del "
    "correo y usa «Reenviar invitación»."
)


@dataclass(frozen=True)
class Opciones:
    departamentos: list[Unidad]
    carreras: list[Unidad]


@dataclass(frozen=True)
class Resultado:
    usuario_id: int
    avisos: list[str]


class ServiciosUsuarios:
    def __init__(self, nueva_unidad: NuevaUnidadAcceso, enlaces: Enlaces, reloj: Reloj,
                 dominios_permitidos: frozenset[str]):
        self.nueva_unidad = nueva_unidad
        self.enlaces = enlaces
        self.reloj = reloj
        self.dominios = dominios_permitidos

    # --- Lectura ----------------------------------------------------------------------------

    def listar(self, actor: Usuario) -> list[Cuenta]:
        actor.exigir_permiso("gestionar_usuarios")
        with self.nueva_unidad() as unidad:
            return unidad.cuentas.listar()

    def buscar(self, actor: Usuario, usuario_id: int) -> Cuenta:
        actor.exigir_permiso("gestionar_usuarios")
        with self.nueva_unidad() as unidad:
            return self._cuenta(unidad, usuario_id)

    def opciones(self, actor: Usuario) -> Opciones:
        actor.exigir_permiso("gestionar_usuarios")
        with self.nueva_unidad() as unidad:
            return Opciones(unidad.organizacion.departamentos(), unidad.organizacion.carreras())

    # --- Escritura ----------------------------------------------------------------------------

    def invitar(self, actor: Usuario, datos: DatosCuenta) -> Resultado:
        actor.exigir_permiso("gestionar_usuarios")
        datos = datos.validada(self.dominios, correo_obligatorio=True)
        with self.nueva_unidad() as unidad:
            if unidad.cuentas.existe_correo(datos.correo):
                raise ReglaIncumplida("Ya existe una cuenta con ese correo.")
            usuario_id = unidad.cuentas.crear(datos.nombre, datos.correo, datos.rol)
            avisos = self._nombrar(unidad, usuario_id, datos)
            token = self.enlaces.emitir(unidad, usuario_id, "activar_cuenta")
            unidad.confirmar()
        avisos.append(self._enviar(datos.nombre, datos.correo, token))
        return Resultado(usuario_id, avisos)

    def editar(self, actor: Usuario, usuario_id: int, datos: DatosCuenta) -> Resultado:
        actor.exigir_permiso("gestionar_usuarios")
        datos = datos.validada(self.dominios, correo_obligatorio=False)
        with self.nueva_unidad() as unidad:
            anterior = self._cuenta(unidad, usuario_id)
            if datos.correo and unidad.cuentas.existe_correo(datos.correo, salvo_id=usuario_id):
                raise ReglaIncumplida("Ya existe otra cuenta con ese correo.")
            if not datos.correo and anterior.tiene_contrasena:
                raise ReglaIncumplida("Una cuenta que ya ingresó al panel necesita su correo.")
            cambia_rol = datos.rol != anterior.rol
            if cambia_rol:
                self._exigir_no_es_uno_mismo(actor, usuario_id, "cambiar tu propio rol")
                self._exigir_otro_administrador(unidad, anterior)
            cambia_cargo = (datos.departamento_id, datos.carrera_id) != (
                anterior.departamento_id, anterior.carrera_id)
            if cambia_rol or cambia_cargo:
                unidad.organizacion.quitar_cargos(usuario_id)
            if cambia_rol:
                # Las asignaciones a programas sueltos son de responsables académicos.
                unidad.organizacion.quitar_asignaciones(usuario_id)
            # El rol se cambia antes de nombrar: la base exige que el coordinador de un
            # departamento tenga el rol de coordinador (disparador exigir_rol).
            unidad.cuentas.actualizar(usuario_id, datos.nombre, datos.correo, datos.rol)
            avisos = self._nombrar(unidad, usuario_id, datos) if (cambia_rol or cambia_cargo) else []
            if datos.correo != anterior.correo:
                # El enlace pendiente iba al correo anterior: deja de servir.
                unidad.enlaces.anular_pendientes(usuario_id)
            unidad.confirmar()
        return Resultado(usuario_id, avisos)

    def reenviar_invitacion(self, actor: Usuario, usuario_id: int) -> Resultado:
        actor.exigir_permiso("gestionar_usuarios")
        with self.nueva_unidad() as unidad:
            cuenta = self._cuenta(unidad, usuario_id)
            if not cuenta.activo:
                raise ReglaIncumplida("La cuenta está desactivada. Reactívala primero.")
            if not cuenta.correo:
                raise ReglaIncumplida("Agrega primero el correo institucional de la persona.")
            if cuenta.tiene_contrasena:
                raise ReglaIncumplida("La persona ya activó su cuenta. Si olvidó su contraseña, "
                                      "puede pedir un enlace con «¿Olvidaste tu contraseña?».")
            token = self.enlaces.emitir(unidad, usuario_id, "activar_cuenta")
            unidad.confirmar()
        return Resultado(usuario_id, [self._enviar(cuenta.nombre, cuenta.correo, token)])

    def desactivar(self, actor: Usuario, usuario_id: int) -> None:
        actor.exigir_permiso("gestionar_usuarios")
        self._exigir_no_es_uno_mismo(actor, usuario_id, "desactivar tu propia cuenta")
        with self.nueva_unidad() as unidad:
            cuenta = self._cuenta(unidad, usuario_id)
            self._exigir_otro_administrador(unidad, cuenta)
            ahora = self.reloj.ahora()
            unidad.cuentas.cambiar_estado(usuario_id, activo=False)
            unidad.sesiones.revocar_todas(usuario_id, ahora)  # sale del panel en ese momento
            unidad.enlaces.anular_pendientes(usuario_id)
            unidad.confirmar()

    def reactivar(self, actor: Usuario, usuario_id: int) -> None:
        actor.exigir_permiso("gestionar_usuarios")
        with self.nueva_unidad() as unidad:
            self._cuenta(unidad, usuario_id)
            unidad.cuentas.cambiar_estado(usuario_id, activo=True)
            unidad.confirmar()

    def crear_primer_administrador(self, nombre: str, correo: str) -> Resultado:
        """Arranque del sistema (scripts/crear_administrador.py), sin un actor que lo autorice.
        Solo funciona mientras no haya ningún administrador activo."""
        datos = DatosCuenta(nombre, correo, "administrador").validada(self.dominios, correo_obligatorio=True)
        with self.nueva_unidad() as unidad:
            if unidad.cuentas.contar_administradores_activos() > 0:
                raise ReglaIncumplida("Ya existe un administrador activo: las demás cuentas se crean desde el panel.")
            if unidad.cuentas.existe_correo(datos.correo):
                raise ReglaIncumplida("Ya existe una cuenta con ese correo.")
            usuario_id = unidad.cuentas.crear(datos.nombre, datos.correo, "administrador")
            token = self.enlaces.emitir(unidad, usuario_id, "activar_cuenta")
            unidad.confirmar()
        return Resultado(usuario_id, [self._enviar(datos.nombre, datos.correo, token)])

    # --- Pasos con nombre propio -------------------------------------------------------------------

    @staticmethod
    def _cuenta(unidad: UnidadDeTrabajoAcceso, usuario_id: int) -> Cuenta:
        cuenta = unidad.cuentas.buscar(usuario_id)
        if cuenta is None:
            raise NoEncontrado("La cuenta no existe.")
        return cuenta

    @staticmethod
    def _exigir_no_es_uno_mismo(actor: Usuario, usuario_id: int, accion: str) -> None:
        if actor.id == usuario_id:
            raise ReglaIncumplida(f"No puedes {accion}: otro administrador debe hacerlo.")

    @staticmethod
    def _exigir_otro_administrador(unidad: UnidadDeTrabajoAcceso, cuenta: Cuenta) -> None:
        """Nunca queda el sistema sin un administrador activo."""
        if cuenta.rol == "administrador" and cuenta.activo and \
                unidad.cuentas.contar_administradores_activos(salvo_id=cuenta.id) == 0:
            raise ReglaIncumplida("Es el único administrador activo. Da acceso a otro administrador primero.")

    @staticmethod
    def _nombrar(unidad: UnidadDeTrabajoAcceso, usuario_id: int, datos: DatosCuenta) -> list[str]:
        """Nombra al coordinador o responsable. Si el cargo tenía a otra persona, la reemplaza
        y lo avisa."""
        if datos.rol == "coordinador":
            unidades, nombrar, cargo = unidad.organizacion.departamentos(), \
                unidad.organizacion.nombrar_coordinador, "coordinador de"
            elegida_id = datos.departamento_id
        elif datos.rol == "responsable_academico":
            unidades, nombrar, cargo = unidad.organizacion.carreras(), \
                unidad.organizacion.nombrar_responsable, "responsable de"
            elegida_id = datos.carrera_id
        else:
            return []
        elegida = next((u for u in unidades if u.id == elegida_id), None)
        if elegida is None:
            raise ReglaIncumplida("El departamento o la carrera elegida no existe.")
        nombrar(elegida.id, usuario_id)
        if elegida.responsable_id not in (None, usuario_id):
            return [f"Reemplaza a {elegida.responsable} como {cargo} {elegida.nombre}."]
        return []

    def _enviar(self, nombre: str, correo: str, token: str) -> str:
        try:
            self.enlaces.enviar(nombre, correo, token, "activar_cuenta")
        except CorreoNoDisponible:
            return AVISO_SIN_CORREO
        return f"Se envió el enlace de activación a {correo}."
