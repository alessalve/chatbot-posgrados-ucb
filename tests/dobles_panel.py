"""Dobles en memoria de los puertos del panel (sustitución de Liskov).

La unidad de trabajo copia el estado al entrar y lo devuelve solo al confirmar: igual
que una transacción, lo que no se confirma se pierde. Los permisos por rol copian la
tabla roles_permisos de la base (migración 22).
"""

import copy
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI

from app.adaptadores.entrada.panel import instalar_panel
from app.aplicacion.errores import CorreoNoDisponible
from app.aplicacion.panel.acceso import Enlaces, ServiciosAcceso
from app.aplicacion.panel.intentos import LimiteDeIntentos
from app.aplicacion.panel.puertos import Cuenta, CuentaConClave, Unidad
from app.aplicacion.panel.usuarios import ServiciosUsuarios
from app.dominio.errores import NoEncontrado, ReglaIncumplida
from app.dominio.seguridad import EnlaceGuardado, SesionGuardada, Usuario

PERMISOS = {
    "administrador": {"gestionar_usuarios"},
    "coordinador": {
        "gestionar_asignaciones", "gestionar_configuracion", "registrar_programa", "editar_programa",
        "duplicar_programa", "publicar_convocatoria", "ver_interesados", "editar_interesados",
        "confirmar_inscripciones", "enviar_invitaciones", "importar_planillas",
    },
    "responsable_academico": {
        "registrar_programa", "editar_programa", "duplicar_programa", "publicar_convocatoria",
        "ver_interesados", "confirmar_inscripciones",
    },
}


class RelojFijo:
    def __init__(self, inicio: datetime = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)):
        self.momento = inicio

    def ahora(self) -> datetime:
        return self.momento

    def avanzar(self, **tiempo) -> None:
        self.momento += timedelta(**tiempo)


class HashFalso:
    """Rápido y transparente para las pruebas; cuenta cuántas veces se verificó."""

    def __init__(self):
        self.verificaciones = 0

    def calcular(self, contrasena: str) -> str:
        return f"$argon2id$prueba${contrasena}"

    def verificar(self, hash_guardado: str, contrasena: str) -> bool:
        self.verificaciones += 1
        return hash_guardado == self.calcular(contrasena)

    def necesita_actualizarse(self, hash_guardado: str) -> bool:
        return False


class CorreoEnMemoria:
    def __init__(self):
        self.enviados: list[tuple[str, str, str]] = []
        self.falla = False

    def enviar(self, destinatario: str, asunto: str, cuerpo: str) -> None:
        if self.falla:
            raise CorreoNoDisponible("sin servidor")
        self.enviados.append((destinatario, asunto, cuerpo))

    def ultimo_token(self) -> str:
        return re.search(r"/panel/acceso/(\S+)", self.enviados[-1][2]).group(1)


@dataclass
class Estado:
    usuarios: dict[int, dict] = field(default_factory=dict)
    departamentos: dict[int, dict] = field(default_factory=lambda: {
        1: {"nombre": "Ingeniería y Ciencias Exactas", "coordinador": None}})
    carreras: dict[int, dict] = field(default_factory=lambda: {
        1: {"nombre": "Ingeniería de Sistemas", "responsable": None, "departamento": 1},
        2: {"nombre": "Ingeniería Industrial", "responsable": None, "departamento": 1}})
    # programa → carrera (todos del departamento 1)
    programas: dict[int, int] = field(default_factory=lambda: {10: 1, 11: 1, 20: 2})
    asignaciones: set[tuple[int, int]] = field(default_factory=set)
    sesiones: dict[str, dict] = field(default_factory=dict)
    enlaces: dict[str, dict] = field(default_factory=dict)
    siguiente_id: int = 1


class BaseEnMemoria:
    def __init__(self):
        self.estado = Estado()

    def agregar_usuario(self, nombre: str, correo: str | None, rol: str, contrasena: str | None = None,
                        activo: bool = True) -> int:
        usuario_id = self.estado.siguiente_id
        self.estado.siguiente_id += 1
        self.estado.usuarios[usuario_id] = {
            "nombre": nombre, "correo": correo, "rol": rol, "activo": activo,
            "hash": HashFalso().calcular(contrasena) if contrasena else None, "ultimo_acceso": None,
        }
        return usuario_id


class CuentasEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def _cuenta(self, usuario_id: int) -> Cuenta:
        u = self.e.usuarios[usuario_id]
        departamento = next((i for i, d in self.e.departamentos.items() if d["coordinador"] == usuario_id), None)
        carrera = next((i for i, c in self.e.carreras.items() if c["responsable"] == usuario_id), None)
        cargo = (self.e.departamentos[departamento]["nombre"] if departamento
                 else self.e.carreras[carrera]["nombre"] if carrera else "")
        return Cuenta(usuario_id, u["nombre"], u["correo"], u["rol"], u["activo"], u["hash"] is not None,
                      departamento, carrera, cargo, u["ultimo_acceso"])

    def buscar_por_correo(self, correo: str) -> CuentaConClave | None:
        for i, u in self.e.usuarios.items():
            if u["correo"] and u["correo"].lower() == correo.lower():
                return CuentaConClave(i, u["nombre"], u["correo"], u["hash"], u["activo"])
        return None

    def buscar(self, usuario_id: int) -> Cuenta | None:
        return self._cuenta(usuario_id) if usuario_id in self.e.usuarios else None

    def listar(self) -> list[Cuenta]:
        return [self._cuenta(i) for i in self.e.usuarios]

    def existe_correo(self, correo: str, salvo_id: int | None = None) -> bool:
        return any(u["correo"] and u["correo"].lower() == correo.lower() and i != salvo_id
                   for i, u in self.e.usuarios.items())

    def contar_administradores_activos(self, salvo_id: int | None = None) -> int:
        return sum(1 for i, u in self.e.usuarios.items()
                   if u["rol"] == "administrador" and u["activo"] and i != salvo_id)

    def crear(self, nombre: str, correo: str, rol: str) -> int:
        usuario_id = self.e.siguiente_id
        self.e.siguiente_id += 1
        self.e.usuarios[usuario_id] = {"nombre": nombre, "correo": correo, "rol": rol, "activo": True,
                                       "hash": None, "ultimo_acceso": None}
        return usuario_id

    def actualizar(self, usuario_id: int, nombre: str, correo: str | None, rol: str) -> None:
        u = self.e.usuarios[usuario_id]
        if u["hash"] and not correo:
            raise ReglaIncumplida("restricción usuarios_contrasena_con_correo")
        u.update(nombre=nombre, correo=correo, rol=rol)

    def cambiar_estado(self, usuario_id: int, activo: bool) -> None:
        self.e.usuarios[usuario_id]["activo"] = activo

    def guardar_contrasena(self, usuario_id: int, hash_contrasena: str) -> None:
        self.e.usuarios[usuario_id]["hash"] = hash_contrasena

    def registrar_acceso(self, usuario_id: int, ahora: datetime) -> None:
        self.e.usuarios[usuario_id]["ultimo_acceso"] = ahora

    def cargar_usuario(self, usuario_id: int) -> Usuario | None:
        u = self.e.usuarios.get(usuario_id)
        if not u or not u["activo"]:
            return None
        programas = {p for p, c in self.e.programas.items()
                     if self.e.carreras[c]["responsable"] == usuario_id
                     or self.e.departamentos[self.e.carreras[c]["departamento"]]["coordinador"] == usuario_id}
        programas |= {p for (usuario, p) in self.e.asignaciones if usuario == usuario_id}
        return Usuario(usuario_id, u["nombre"], u["correo"] or "", u["rol"],
                       frozenset(PERMISOS[u["rol"]]), frozenset(programas))


class OrganizacionEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def _unidades(self, tabla: dict, clave: str) -> list[Unidad]:
        return [Unidad(i, d["nombre"], d[clave],
                       self.e.usuarios[d[clave]]["nombre"] if d[clave] else None)
                for i, d in tabla.items()]

    def departamentos(self) -> list[Unidad]:
        return self._unidades(self.e.departamentos, "coordinador")

    def carreras(self) -> list[Unidad]:
        return self._unidades(self.e.carreras, "responsable")

    def _exigir_rol(self, usuario_id: int, rol: str) -> None:
        # Igual que el disparador exigir_rol de la migración 23.
        if self.e.usuarios[usuario_id]["rol"] != rol:
            raise ReglaIncumplida(f"El usuario {usuario_id} no tiene el rol «{rol}».")

    def nombrar_coordinador(self, departamento_id: int, usuario_id: int) -> None:
        if departamento_id not in self.e.departamentos:
            raise NoEncontrado("El departamento no existe.")
        self._exigir_rol(usuario_id, "coordinador")
        self.e.departamentos[departamento_id]["coordinador"] = usuario_id

    def nombrar_responsable(self, carrera_id: int, usuario_id: int) -> None:
        if carrera_id not in self.e.carreras:
            raise NoEncontrado("La carrera no existe.")
        self._exigir_rol(usuario_id, "responsable_academico")
        self.e.carreras[carrera_id]["responsable"] = usuario_id

    def quitar_cargos(self, usuario_id: int) -> None:
        for d in self.e.departamentos.values():
            if d["coordinador"] == usuario_id:
                d["coordinador"] = None
        for c in self.e.carreras.values():
            if c["responsable"] == usuario_id:
                c["responsable"] = None

    def quitar_asignaciones(self, usuario_id: int) -> None:
        self.e.asignaciones = {a for a in self.e.asignaciones if a[0] != usuario_id}


class SesionesEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def crear(self, usuario_id, huella, creada_en, expira_en) -> None:
        self.e.sesiones[huella] = {"usuario": usuario_id, "creada": creada_en, "expira": expira_en,
                                   "uso": None, "revocada": None}

    def buscar(self, huella) -> SesionGuardada | None:
        s = self.e.sesiones.get(huella)
        return SesionGuardada(s["usuario"], s["creada"], s["expira"], s["uso"], s["revocada"] is not None) if s else None

    def marcar_uso(self, huella, ahora) -> None:
        self.e.sesiones[huella]["uso"] = ahora

    def revocar(self, huella, ahora) -> None:
        if huella in self.e.sesiones and self.e.sesiones[huella]["revocada"] is None:
            self.e.sesiones[huella]["revocada"] = ahora

    def revocar_todas(self, usuario_id, ahora) -> None:
        for s in self.e.sesiones.values():
            if s["usuario"] == usuario_id and s["revocada"] is None:
                s["revocada"] = ahora


class EnlacesEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def crear(self, usuario_id, huella, finalidad, creado_en, expira_en) -> None:
        self.e.enlaces[huella] = {"usuario": usuario_id, "finalidad": finalidad, "expira": expira_en, "usado": None}

    def buscar(self, huella) -> EnlaceGuardado | None:
        x = self.e.enlaces.get(huella)
        return EnlaceGuardado(x["usuario"], x["finalidad"], x["expira"], x["usado"] is not None) if x else None

    def consumir(self, huella, ahora) -> None:
        x = self.e.enlaces[huella]
        if x["usado"] is not None or ahora >= x["expira"]:  # como el disparador de la migración 27
            raise ReglaIncumplida("El token ya se consumió o venció.")
        x["usado"] = ahora

    def anular_pendientes(self, usuario_id) -> None:
        self.e.enlaces = {h: x for h, x in self.e.enlaces.items()
                          if not (x["usuario"] == usuario_id and x["usado"] is None)}


class UnidadEnMemoria:
    def __init__(self, base: BaseEnMemoria):
        self.base = base

    def __enter__(self):
        self._copia = copy.deepcopy(self.base.estado)
        self.cuentas = CuentasEnMemoria(self._copia)
        self.organizacion = OrganizacionEnMemoria(self._copia)
        self.sesiones = SesionesEnMemoria(self._copia)
        self.enlaces = EnlacesEnMemoria(self._copia)
        return self

    def confirmar(self) -> None:
        self.base.estado = copy.deepcopy(self._copia)

    def __exit__(self, *_) -> None:
        self._copia = None


@dataclass
class Panel:
    base: BaseEnMemoria
    reloj: RelojFijo
    hashes: HashFalso
    correo: CorreoEnMemoria
    acceso: ServiciosAcceso
    usuarios: ServiciosUsuarios

    def aplicacion(self, cookies_seguras: bool = False) -> FastAPI:
        aplicacion = FastAPI()
        instalar_panel(aplicacion, self.acceso, self.usuarios, cookies_seguras=cookies_seguras)
        return aplicacion


def crear_panel() -> Panel:
    base, reloj, hashes, correo = BaseEnMemoria(), RelojFijo(), HashFalso(), CorreoEnMemoria()
    enlaces = Enlaces(correo, reloj, "http://panel.prueba")
    nueva_unidad = lambda: UnidadEnMemoria(base)  # noqa: E731
    ventana = timedelta(minutes=15)
    acceso = ServiciosAcceso(nueva_unidad, hashes, reloj, enlaces,
                             LimiteDeIntentos(reloj, 5, ventana), LimiteDeIntentos(reloj, 20, ventana),
                             LimiteDeIntentos(reloj, 3, ventana))
    usuarios = ServiciosUsuarios(nueva_unidad, enlaces, reloj, frozenset({"ucb.edu.bo"}))
    return Panel(base, reloj, hashes, correo, acceso, usuarios)
