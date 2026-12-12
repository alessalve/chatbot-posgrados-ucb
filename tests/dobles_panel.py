"""Dobles en memoria de los puertos del panel (sustitución de Liskov).

La unidad de trabajo copia el estado al entrar y lo devuelve solo al confirmar: igual
que una transacción, lo que no se confirma se pierde. Los permisos por rol copian la
tabla roles_permisos de la base (migración 22).
"""

import copy
import re
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import FastAPI

from app.adaptadores.entrada.panel import instalar_panel
from app.aplicacion.errores import CorreoNoDisponible
from app.aplicacion.panel.academico import ServiciosAcademicos, ServiciosDocentes
from app.aplicacion.panel.archivos import ServiciosArchivos, ServiciosQrPago
from app.aplicacion.panel.enlaces import ServiciosEnlaces
from app.aplicacion.panel.acceso import Enlaces, ServiciosAcceso
from app.aplicacion.panel.convocatorias import ServiciosConvocatorias, ServiciosProgramas
from app.aplicacion.panel.inscripcion import (
    ServiciosContactos,
    ServiciosInscripcion,
    ServiciosPerfiles,
    ServiciosTitulacion,
)
from app.aplicacion.panel.interesados import ServiciosInteresados
from app.aplicacion.panel.pagos import ServiciosDescuentos, ServiciosMediosPago, ServiciosPlanes
from app.aplicacion.panel.planillas import ServiciosPlanillas
from app.adaptadores.salida.excel.planillas import PlanillasExcel
from app.aplicacion.panel.intentos import LimiteDeIntentos
from app.aplicacion.panel.puertos import (
    ArchivoGuardado,
    Convocatoria,
    ContactoGuardado,
    Cuenta,
    CuentaConClave,
    Docente,
    DescuentoGuardado,
    EnlaceRegistrado,
    FilaConvocatoria,
    FilaSeguimiento,
    FiltroSeguimiento,
    LugarDePrograma,
    MedioDePago,
    Modulo,
    PasoGuardado,
    Perfil,
    PerfilGuardado,
    Persona,
    PersonaGuardada,
    Programa,
    ProgramaConResponsables,
    RequisitoGuardado,
    Unidad,
)
from app.aplicacion.panel.usuarios import ServiciosUsuarios
from app.dominio.archivos import ArchivoValidado, validar_archivo
from app.dominio.convocatorias import DatosConvocatoria, DatosPrograma
from app.dominio.docencia import DatosDocente, DatosModulo
from app.dominio.interesados import DatosPersona, DatosSeguimiento
from app.dominio.pagos import CuentaBancaria, Descuento, PlanDePago
from app.dominio.procedimientos import DatosContacto, DatosPaso, DatosPerfil, DatosRequisito
from app.dominio.errores import NoEncontrado, ReglaIncumplida
from app.dominio.seguridad import EnlaceGuardado, SesionGuardada, Usuario

# Pequeño, para probar el límite sin mover megabytes.
TAMANO_MAXIMO_PRUEBAS = 64 * 1024

# Contenidos con la firma de cada formato (los primeros bytes son los que cuentan).
PDF = b"%PDF-1.7\n% contenido de prueba\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32

PERMISOS = {
    "administrador": {"gestionar_usuarios"},
    "coordinador": {
        "gestionar_asignaciones", "gestionar_configuracion", "registrar_programa", "editar_programa",
        "duplicar_programa", "publicar_convocatoria", "ver_interesados", "editar_interesados",
        "confirmar_inscripciones", "enviar_invitaciones", "importar_planillas",
    },
    # Migración 30: sobre las personas de su alcance, lo mismo que el coordinador.
    "responsable_academico": {
        "registrar_programa", "editar_programa", "duplicar_programa", "publicar_convocatoria",
        "ver_interesados", "confirmar_inscripciones", "editar_interesados", "importar_planillas",
        "enviar_invitaciones",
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
    # programa → carrera (None: del departamento). Todos son del departamento 1.
    programas: dict[int, int | None] = field(default_factory=lambda: {10: 1, 11: 1, 20: 2})
    nombres_programa: dict[int, str] = field(default_factory=lambda: {
        10: "Diplomado en Ciberseguridad", 11: "Diplomado en Redes", 20: "Diplomado en Calidad"})
    tipos: dict[int, str] = field(default_factory=lambda: {1: "Diplomado", 2: "Especialidad"})
    convocatorias: dict[int, dict] = field(default_factory=dict)
    # Etapa 3. módulo → {convocatoria, orden, datos: DatosModulo}; docente → DatosDocente.
    modulos: dict[int, dict] = field(default_factory=dict)
    docentes: dict[int, DatosDocente] = field(default_factory=dict)
    tipos_contenido: dict[int, str] = field(default_factory=lambda: {
        1: "Módulo", 2: "Diplomado", 3: "Trabajo final"})
    # Etapa 4. convocatoria → PlanDePago; medio → {tipo, cuenta, habilitado}; descuento → Descuento.
    planes: dict[int, PlanDePago] = field(default_factory=dict)
    medios: dict[int, dict] = field(default_factory=dict)
    descuentos: dict[int, Descuento] = field(default_factory=dict)
    perfiles: dict[int, dict] = field(default_factory=lambda: {
        1: {"codigo": "titulacion_diplomado", "nombre": "Titulación vía diplomado", "orden": 1, "activo": True},
        2: {"codigo": "alumni", "nombre": "Alumni UCB", "orden": 2, "activo": True},
        3: {"codigo": "externo", "nombre": "Profesional externo", "orden": 3, "activo": False}})
    # Etapa 5. paso → {alcance, datos: DatosPaso}; requisito → {tipo, datos}; contacto → DatosContacto.
    pasos_inscripcion: dict[int, dict] = field(default_factory=dict)
    pasos_titulacion: dict[int, dict] = field(default_factory=dict)
    requisitos: dict[int, dict] = field(default_factory=dict)
    contactos: dict[int, DatosContacto] = field(default_factory=dict)
    temas_contacto: dict[int, str] = field(default_factory=lambda: {1: "Titulación", 2: "Administrativo"})
    # Etapa 6. archivo → ArchivoGuardado; enlace web → EnlaceRegistrado.
    archivos: dict[int, ArchivoGuardado] = field(default_factory=dict)
    enlaces_web: dict[int, EnlaceRegistrado] = field(default_factory=dict)
    # Etapa 7. persona → {datos, revision, canal, creado_en}; interés → {...}; inscripción → {...}.
    personas: dict[int, dict] = field(default_factory=dict)
    intereses: dict[int, dict] = field(default_factory=dict)
    inscripciones: dict[int, dict] = field(default_factory=dict)
    consentimientos: dict[tuple[int, str], dict] = field(default_factory=dict)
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
                     if (c is not None and self.e.carreras[c]["responsable"] == usuario_id)
                     or self.e.departamentos[1]["coordinador"] == usuario_id}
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


class ConvocatoriasEnMemoria:
    """Cada convocatoria: programa, estado, revisión, datos, plan, módulos, interesados e inscritos."""

    def __init__(self, estado: Estado):
        self.e = estado

    def _nuevo_id(self) -> int:
        nuevo = self.e.siguiente_id
        self.e.siguiente_id += 1
        return nuevo

    def agregar(self, programa_id: int, datos: DatosConvocatoria, estado="borrador", plan=False,
                modulos=0, intereses=0) -> int:
        """Atajo de las pruebas para preparar datos."""
        convocatoria_id = self._nuevo_id()
        self.e.convocatorias[convocatoria_id] = {
            "programa": programa_id, "estado": estado, "revision": 1, "datos": datos,
            "intereses": intereses, "inscripciones": 0}
        if plan:
            self.e.planes[convocatoria_id] = PLAN_DE_PRUEBA
        for n in range(1, modulos + 1):
            self.e.modulos[self._nuevo_id()] = {
                "convocatoria": convocatoria_id, "orden": n,
                "datos": DatosModulo(f"Módulo {n}", 1, f"Descripción del módulo {n}.")}
        return convocatoria_id

    def _modulos_de(self, convocatoria_id) -> list[tuple[int, dict]]:
        return sorted(((i, m) for i, m in self.e.modulos.items() if m["convocatoria"] == convocatoria_id),
                      key=lambda par: par[1]["orden"])

    def listar(self, programas, programa_id, estado) -> list[FilaConvocatoria]:
        return [
            FilaConvocatoria(i, c["programa"], self.e.nombres_programa[c["programa"]], c["datos"].numero_version,
                             c["estado"], c["datos"].fecha_inicio, c["datos"].sede)
            for i, c in self.e.convocatorias.items()
            if c["programa"] in programas and programa_id in (None, c["programa"]) and estado in (None, c["estado"])
        ]

    def buscar(self, convocatoria_id) -> Convocatoria | None:
        c = self.e.convocatorias.get(convocatoria_id)
        if c is None:
            return None
        return Convocatoria(convocatoria_id, c["programa"], self.e.nombres_programa[c["programa"]], "Diplomado",
                            c["estado"], c["revision"], c["datos"], convocatoria_id in self.e.planes,
                            len(self._modulos_de(convocatoria_id)),
                            c["intereses"], c["inscripciones"])

    def existe_version(self, programa_id, numero_version, salvo_id=None) -> bool:
        return any(c["programa"] == programa_id and c["datos"].numero_version == numero_version and i != salvo_id
                   for i, c in self.e.convocatorias.items())

    def siguiente_version(self, programa_id) -> int:
        return max((c["datos"].numero_version for c in self.e.convocatorias.values()
                    if c["programa"] == programa_id), default=0) + 1

    def ultima_sede(self, programa_id) -> str | None:
        propias = sorted((c["datos"].numero_version, c["datos"].sede) for c in self.e.convocatorias.values()
                         if c["programa"] == programa_id)
        return propias[-1][1] if propias else None

    def crear(self, programa_id, datos) -> int:
        return self.agregar(programa_id, datos)

    def actualizar(self, convocatoria_id, revision, datos) -> bool:
        c = self.e.convocatorias[convocatoria_id]
        if c["revision"] != revision:
            return False
        c.update(datos=datos, revision=revision + 1)  # como el disparador de la migración 25
        return True

    def cambiar_estado(self, convocatoria_id, revision, estado) -> bool:
        c = self.e.convocatorias[convocatoria_id]
        if c["revision"] != revision:
            return False
        c.update(estado=estado, revision=revision + 1)
        return True

    def duplicar(self, convocatoria_id, numero_version) -> int:
        o = self.e.convocatorias[convocatoria_id]
        datos = replace(o["datos"], numero_version=numero_version, fecha_inicio=None, fecha_fin=None)
        nueva = self.agregar(o["programa"], datos)
        if convocatoria_id in self.e.planes:
            self.e.planes[nueva] = self.e.planes[convocatoria_id]
        for _, m in self._modulos_de(convocatoria_id):  # con sus docentes, emparejados por orden
            self.e.modulos[self._nuevo_id()] = {**m, "convocatoria": nueva}
        return nueva

    def eliminar(self, convocatoria_id) -> None:
        if self.e.convocatorias[convocatoria_id]["estado"] != "borrador":  # disparador de la migración 27
            raise ReglaIncumplida("Solo se puede eliminar una convocatoria en borrador.")
        del self.e.convocatorias[convocatoria_id]
        for modulo_id, _ in self._modulos_de(convocatoria_id):  # ON DELETE CASCADE
            del self.e.modulos[modulo_id]
        self.e.planes.pop(convocatoria_id, None)


# Como el plan real de la V5: Bs 4.300 = 1.000 + 4 × 825.
PLAN_DE_PRUEBA = PlanDePago(Decimal("4300.00"), "Regular", "BOB", Decimal("1000.00"), 4, Decimal("825.00"), True)


class PlanesEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def buscar(self, convocatoria_id) -> PlanDePago | None:
        return self.e.planes.get(convocatoria_id)

    def guardar(self, convocatoria_id, plan) -> None:
        if plan.en_cuotas and plan.pago_inicial + plan.cantidad_cuotas * plan.monto_cuota != plan.monto_total:
            raise ReglaIncumplida("CHECK planes_pago_total_cuadra")  # la última barrera de la base
        self.e.planes[convocatoria_id] = plan

    def eliminar(self, convocatoria_id) -> None:
        self.e.planes.pop(convocatoria_id, None)


class MediosEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def _medio(self, medio_id) -> MedioDePago:
        m = self.e.medios[medio_id]
        return MedioDePago(medio_id, m["tipo"], m["cuenta"], m["habilitado"], m.get("archivo_id"))

    def listar(self) -> list[MedioDePago]:
        return [self._medio(i) for i in sorted(self.e.medios)]

    def buscar(self, medio_id) -> MedioDePago | None:
        return self._medio(medio_id) if medio_id in self.e.medios else None

    def crear_cuenta(self, cuenta) -> int:
        medio_id = self.e.siguiente_id
        self.e.siguiente_id += 1
        self.e.medios[medio_id] = {"tipo": "cuenta_bancaria", "cuenta": cuenta, "habilitado": True}
        return medio_id

    def crear_qr(self, archivo_id) -> int:
        archivo = self.e.archivos.get(archivo_id)
        if archivo is None or archivo.tipo != "qr_pago":
            raise ReglaIncumplida("FK medios_pago_archivo_qr")  # la última barrera de la base
        medio_id = self.e.siguiente_id
        self.e.siguiente_id += 1
        self.e.medios[medio_id] = {"tipo": "qr", "cuenta": None, "habilitado": True, "archivo_id": archivo_id}
        return medio_id

    def actualizar_cuenta(self, medio_id, cuenta) -> None:
        self.e.medios[medio_id]["cuenta"] = cuenta

    def habilitar(self, medio_id, habilitado) -> None:
        self.e.medios[medio_id]["habilitado"] = habilitado

    def eliminar(self, medio_id) -> None:
        del self.e.medios[medio_id]


class DescuentosEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def _descuento(self, descuento_id) -> DescuentoGuardado:
        d = self.e.descuentos[descuento_id]
        perfil = self.e.perfiles[d.perfil_id] if d.perfil_id else {"nombre": None, "activo": True}
        return DescuentoGuardado(descuento_id, d, perfil["nombre"], perfil["activo"])

    def listar(self) -> list[DescuentoGuardado]:
        return [self._descuento(i) for i in sorted(self.e.descuentos)]

    def buscar(self, descuento_id) -> DescuentoGuardado | None:
        return self._descuento(descuento_id) if descuento_id in self.e.descuentos else None

    def existe_nombre(self, nombre, salvo_id=None) -> bool:
        return any(d.nombre.lower() == nombre.lower() and i != salvo_id for i, d in self.e.descuentos.items())

    def perfiles(self) -> list[Perfil]:
        return [Perfil(i, p["nombre"], p["activo"]) for i, p in sorted(self.e.perfiles.items(), key=lambda x: x[1]["orden"])]

    def crear(self, descuento) -> int:
        descuento_id = self.e.siguiente_id
        self.e.siguiente_id += 1
        self.e.descuentos[descuento_id] = descuento
        return descuento_id

    def actualizar(self, descuento_id, descuento) -> None:
        self.e.descuentos[descuento_id] = descuento

    def eliminar(self, descuento_id) -> None:
        del self.e.descuentos[descuento_id]


class PasosEnMemoria:
    def __init__(self, pasos: dict[int, dict], estado: Estado):
        self.pasos = pasos
        self.e = estado

    def listar(self, alcance) -> list[PasoGuardado]:
        return sorted((PasoGuardado(i, p["alcance"], p["datos"]) for i, p in self.pasos.items()
                       if p["alcance"] == alcance), key=lambda paso: paso.datos.orden)

    def buscar(self, paso_id) -> PasoGuardado | None:
        p = self.pasos.get(paso_id)
        return PasoGuardado(paso_id, p["alcance"], p["datos"]) if p else None

    def existe_orden(self, alcance, orden, salvo_id=None) -> bool:
        return any(p["alcance"] == alcance and p["datos"].orden == orden and i != salvo_id
                   for i, p in self.pasos.items())

    def crear(self, alcance, datos) -> int:
        if self.existe_orden(alcance, datos.orden):  # pasos_*_orden_unico
            raise ReglaIncumplida("Orden repetido.")
        paso_id = self.e.siguiente_id
        self.e.siguiente_id += 1
        self.pasos[paso_id] = {"alcance": alcance, "datos": datos}
        return paso_id

    def actualizar(self, paso_id, datos) -> None:
        self.pasos[paso_id]["datos"] = datos

    def eliminar(self, paso_id) -> None:
        del self.pasos[paso_id]


class RequisitosEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def listar(self, tipo_programa_id) -> list[RequisitoGuardado]:
        return [RequisitoGuardado(i, r["tipo"], r["datos"]) for i, r in sorted(self.e.requisitos.items())
                if r["tipo"] == tipo_programa_id]

    def buscar(self, requisito_id) -> RequisitoGuardado | None:
        r = self.e.requisitos.get(requisito_id)
        return RequisitoGuardado(requisito_id, r["tipo"], r["datos"]) if r else None

    def existe_documento(self, tipo_programa_id, documento, salvo_id=None) -> bool:
        return any(r["tipo"] == tipo_programa_id and r["datos"].documento.lower() == documento.strip().lower()
                   and i != salvo_id for i, r in self.e.requisitos.items())

    def crear(self, tipo_programa_id, datos) -> int:
        requisito_id = self.e.siguiente_id
        self.e.siguiente_id += 1
        self.e.requisitos[requisito_id] = {"tipo": tipo_programa_id, "datos": datos}
        return requisito_id

    def actualizar(self, requisito_id, datos) -> None:
        self.e.requisitos[requisito_id]["datos"] = datos

    def eliminar(self, requisito_id) -> None:
        del self.e.requisitos[requisito_id]


class PerfilesEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def _perfil(self, perfil_id) -> PerfilGuardado:
        p = self.e.perfiles[perfil_id]
        return PerfilGuardado(perfil_id, p["codigo"], DatosPerfil(p["nombre"], p.get("descripcion", "Descripción.")),
                              p["orden"], p["activo"])

    def listar(self) -> list[PerfilGuardado]:
        return sorted((self._perfil(i) for i in self.e.perfiles), key=lambda p: p.orden)

    def buscar(self, perfil_id) -> PerfilGuardado | None:
        return self._perfil(perfil_id) if perfil_id in self.e.perfiles else None

    def existe_nombre(self, nombre, salvo_id=None) -> bool:
        return any(p["nombre"].lower() == nombre.strip().lower() and i != salvo_id for i, p in self.e.perfiles.items())

    def existe_codigo(self, codigo) -> bool:
        return any(p["codigo"] == codigo for p in self.e.perfiles.values())

    def crear(self, codigo, datos) -> int:
        perfil_id = self.e.siguiente_id
        self.e.siguiente_id += 1
        orden = max((p["orden"] for p in self.e.perfiles.values()), default=0) + 1
        self.e.perfiles[perfil_id] = {"codigo": codigo, "nombre": datos.nombre, "descripcion": datos.descripcion,
                                      "orden": orden, "activo": True}
        return perfil_id

    def actualizar(self, perfil_id, datos) -> None:
        self.e.perfiles[perfil_id].update(nombre=datos.nombre, descripcion=datos.descripcion)

    def activar(self, perfil_id, activo) -> None:
        self.e.perfiles[perfil_id]["activo"] = activo

    def intercambiar(self, perfil_id, otro_id) -> None:
        a, b = self.e.perfiles[perfil_id], self.e.perfiles[otro_id]
        a["orden"], b["orden"] = b["orden"], a["orden"]


class ContactosEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def _contacto(self, contacto_id) -> ContactoGuardado:
        datos = self.e.contactos[contacto_id]
        return ContactoGuardado(contacto_id, datos, self.e.temas_contacto[datos.tipo_id])

    def listar(self) -> list[ContactoGuardado]:
        return sorted((self._contacto(i) for i in self.e.contactos), key=lambda c: (c.datos.tipo_id, c.id))

    def buscar(self, contacto_id) -> ContactoGuardado | None:
        return self._contacto(contacto_id) if contacto_id in self.e.contactos else None

    def temas(self) -> list[tuple[int, str]]:
        return sorted(self.e.temas_contacto.items())

    def crear(self, datos) -> int:
        contacto_id = self.e.siguiente_id
        self.e.siguiente_id += 1
        self.e.contactos[contacto_id] = datos
        return contacto_id

    def actualizar(self, contacto_id, datos) -> None:
        self.e.contactos[contacto_id] = datos

    def eliminar(self, contacto_id) -> None:
        del self.e.contactos[contacto_id]


class CatalogosEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def tipos_programa(self) -> list[tuple[int, str]]:
        return sorted(self.e.tipos.items())

    def tipo_diplomado(self) -> int | None:
        return next((i for i, nombre in self.e.tipos.items() if nombre == "Diplomado"), None)

    def carreras(self) -> list[tuple[int, str]]:
        return [(i, c["nombre"]) for i, c in sorted(self.e.carreras.items())]

    def plantillas(self) -> list[tuple[int, str]]:
        return sorted(((i, a.titulo) for i, a in self.e.archivos.items() if a.tipo == "plantilla" and a.vigente),
                      key=lambda p: p[1])


class AlmacenEnMemoria:
    """Hace de la carpeta almacenamiento/. No es parte de la transacción, igual que el disco."""

    def __init__(self):
        self.guardados: dict[str, bytes] = {}
        self.descartados: list[str] = []
        self.contador = 0

    def guardar(self, carpeta, extension, contenido) -> str:
        self.contador += 1
        ruta = f"{carpeta}/generado{self.contador}.{extension}"
        self.guardados[ruta] = contenido
        return ruta

    def descartar(self, ruta) -> None:
        self.guardados.pop(ruta, None)
        self.descartados.append(ruta)

    def leer(self, ruta) -> bytes | None:
        return self.guardados.get(ruta)

    def descartar_carpeta(self, carpeta) -> None:
        for ruta in [r for r in self.guardados if r.rpartition("/")[0] == carpeta]:
            self.descartar(ruta)


class ArchivosEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def listar(self, convocatoria_id) -> list[ArchivoGuardado]:
        return sorted((a for a in self.e.archivos.values() if a.convocatoria_id == convocatoria_id),
                      key=lambda a: -a.id)

    def buscar(self, archivo_id) -> ArchivoGuardado | None:
        return self.e.archivos.get(archivo_id)

    def buscar_por_hash(self, convocatoria_id, hash_sha256) -> ArchivoGuardado | None:
        return next((a for a in self.e.archivos.values()
                     if a.convocatoria_id == convocatoria_id and a.hash_sha256 == hash_sha256), None)

    def vigentes(self, convocatoria_id, tipo) -> list[ArchivoGuardado]:
        return [a for a in self.listar(convocatoria_id) if a.tipo == tipo and a.vigente]

    def crear(self, convocatoria_id, archivo: ArchivoValidado, ruta) -> int:
        # Las últimas barreras de la base: misma huella en el mismo lugar, un solo
        # brochure, afiche o guía vigente.
        if self.buscar_por_hash(convocatoria_id, archivo.hash_sha256):
            raise ReglaIncumplida("UNIQUE archivos_convocatoria_id_hash_sha256_key")
        if archivo.tipo in ("brochure", "afiche", "guia_titulacion") and self.vigentes(convocatoria_id, archivo.tipo):
            raise ReglaIncumplida("UNIQUE archivos_vigente_unico_por_convocatoria")
        archivo_id = self.e.siguiente_id
        self.e.siguiente_id += 1
        self.e.archivos[archivo_id] = ArchivoGuardado(
            archivo_id, convocatoria_id, archivo.tipo, archivo.titulo, archivo.nombre_archivo, archivo.tipo_mime,
            archivo.tamano_bytes, archivo.hash_sha256, ruta, True, datetime(2026, 12, 12, 9, 0, tzinfo=UTC))
        return archivo_id

    def retirar(self, archivo_id) -> None:
        self.e.archivos[archivo_id] = replace(self.e.archivos[archivo_id], vigente=False)

    def reactivar(self, archivo_id, titulo) -> None:
        self.e.archivos[archivo_id] = replace(self.e.archivos[archivo_id], vigente=True, titulo=titulo)

    def trasladar_referencias(self, anterior_id, nuevo_id) -> None:
        for r in self.e.requisitos.values():
            if r["datos"].archivo_id == anterior_id:
                r["datos"] = replace(r["datos"], archivo_id=nuevo_id)
        for m in self.e.medios.values():
            if m.get("archivo_id") == anterior_id:
                m["archivo_id"] = nuevo_id

    def requisitos_que_usan(self, archivo_id) -> list[str]:
        return [r["datos"].documento for _, r in sorted(self.e.requisitos.items())
                if r["datos"].archivo_id == archivo_id]

    def medios_que_usan(self, archivo_id) -> list[int]:
        return [i for i, m in sorted(self.e.medios.items()) if m.get("archivo_id") == archivo_id]


class EnlacesWebEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def vigente(self, convocatoria_id, tipo) -> EnlaceRegistrado | None:
        return next((x for x in self.e.enlaces_web.values()
                     if x.convocatoria_id == convocatoria_id and x.tipo == tipo and x.vigente), None)

    def crear(self, convocatoria_id, tipo, url) -> int:
        if self.vigente(convocatoria_id, tipo):
            raise ReglaIncumplida("UNIQUE enlaces_vigente_unico")
        enlace_id = self.e.siguiente_id
        self.e.siguiente_id += 1
        self.e.enlaces_web[enlace_id] = EnlaceRegistrado(enlace_id, convocatoria_id, tipo, url, True)
        return enlace_id

    def retirar(self, enlace_id) -> None:
        self.e.enlaces_web[enlace_id] = replace(self.e.enlaces_web[enlace_id], vigente=False)


class ModulosEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado
        self._convocatorias = ConvocatoriasEnMemoria(estado)

    def _modulo(self, modulo_id) -> Modulo:
        m = self.e.modulos[modulo_id]
        nombres = sorted(self.e.docentes[d].nombre_completo for d in m["datos"].docentes)
        return Modulo(modulo_id, m["convocatoria"], m["orden"], self.e.tipos_contenido[m["datos"].tipo_id],
                      m["datos"], nombres)

    def listar(self, convocatoria_id) -> list[Modulo]:
        return [self._modulo(i) for i, _ in self._convocatorias._modulos_de(convocatoria_id)]

    def buscar(self, modulo_id) -> Modulo | None:
        return self._modulo(modulo_id) if modulo_id in self.e.modulos else None

    def tipos(self) -> list[tuple[int, str]]:
        return sorted(self.e.tipos_contenido.items())

    def agregar(self, convocatoria_id, datos) -> int:
        orden = len(self._convocatorias._modulos_de(convocatoria_id)) + 1
        modulo_id = self._convocatorias._nuevo_id()
        self.e.modulos[modulo_id] = {"convocatoria": convocatoria_id, "orden": orden, "datos": datos}
        return modulo_id

    def actualizar(self, modulo_id, datos) -> None:
        self.e.modulos[modulo_id]["datos"] = datos

    def intercambiar(self, modulo_id, otro_id) -> None:
        a, b = self.e.modulos[modulo_id], self.e.modulos[otro_id]
        a["orden"], b["orden"] = b["orden"], a["orden"]

    def eliminar(self, modulo_id) -> None:
        borrado = self.e.modulos.pop(modulo_id)
        for m in self.e.modulos.values():
            if m["convocatoria"] == borrado["convocatoria"] and m["orden"] > borrado["orden"]:
                m["orden"] -= 1


class DocentesEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def _docente(self, docente_id) -> Docente:
        dicta = [f"{self.e.nombres_programa[self.e.convocatorias[m['convocatoria']]['programa']]} · versión "
                 f"{self.e.convocatorias[m['convocatoria']]['datos'].numero_version} · {m['datos'].nombre}"
                 for m in self.e.modulos.values() if docente_id in m["datos"].docentes]
        return Docente(docente_id, self.e.docentes[docente_id], dicta)

    def listar(self, busqueda) -> list[Docente]:
        def comparable(texto):
            return texto.lower().translate(str.maketrans("áéíóúüñ", "aeiouun"))
        return sorted((self._docente(i) for i, d in self.e.docentes.items()
                       if busqueda is None or comparable(busqueda) in comparable(d.nombre_completo)),
                      key=lambda d: d.datos.nombre_completo)

    def buscar(self, docente_id) -> Docente | None:
        return self._docente(docente_id) if docente_id in self.e.docentes else None

    def existe_nombre(self, nombre, salvo_id=None) -> bool:
        return any(d.nombre_completo.lower() == nombre.lower() and i != salvo_id for i, d in self.e.docentes.items())

    def existentes(self, ids) -> set[int]:
        return set(ids) & set(self.e.docentes)

    def crear(self, datos) -> int:
        docente_id = self.e.siguiente_id
        self.e.siguiente_id += 1
        self.e.docentes[docente_id] = datos
        return docente_id

    def actualizar(self, docente_id, datos) -> None:
        self.e.docentes[docente_id] = datos

    def eliminar(self, docente_id) -> None:
        if any(docente_id in m["datos"].docentes for m in self.e.modulos.values()):  # clave foránea
            raise ReglaIncumplida("El docente dicta algún módulo.")
        del self.e.docentes[docente_id]


class ProgramasEnMemoria:
    def __init__(self, estado: Estado):
        self.e = estado

    def _programa(self, programa_id) -> Programa:
        carrera = self.e.programas[programa_id]
        return Programa(programa_id, self.e.nombres_programa[programa_id], "Diplomado",
                        self.e.carreras[carrera]["nombre"] if carrera else None)

    def listar(self, programas) -> list[Programa]:
        return [self._programa(p) for p in sorted(self.e.programas) if p in programas]

    def tipos(self) -> list[tuple[int, str]]:
        return list(self.e.tipos.items())

    def lugares_para(self, usuario_id) -> list[LugarDePrograma]:
        lugares = []
        if self.e.departamentos[1]["coordinador"] == usuario_id:
            lugares.append(LugarDePrograma(1, None, self.e.departamentos[1]["nombre"]))
        lugares += [LugarDePrograma(1, i, c["nombre"]) for i, c in self.e.carreras.items()
                    if self.e.departamentos[1]["coordinador"] == usuario_id or c["responsable"] == usuario_id]
        return lugares

    def existe_nombre(self, departamento_id, nombre) -> bool:
        return any(n.lower() == nombre.lower() for n in self.e.nombres_programa.values())

    def crear(self, departamento_id, datos: DatosPrograma) -> int:
        programa_id = self.e.siguiente_id
        self.e.siguiente_id += 1
        self.e.programas[programa_id] = datos.carrera_id
        self.e.nombres_programa[programa_id] = datos.nombre
        return programa_id

    def con_responsables(self, programas) -> list[ProgramaConResponsables]:
        resultado = []
        for programa in self.listar(programas):
            carrera = self.e.programas[programa.id]
            responsable = self.e.carreras[carrera]["responsable"] if carrera else None
            asignados = [Persona(u, self.e.usuarios[u]["nombre"]) for (u, p) in sorted(self.e.asignaciones)
                         if p == programa.id]
            resultado.append(ProgramaConResponsables(
                programa, self.e.usuarios[responsable]["nombre"] if responsable else None, asignados))
        return resultado

    def responsables_activos(self) -> list[Persona]:
        return [Persona(i, u["nombre"]) for i, u in self.e.usuarios.items()
                if u["rol"] == "responsable_academico" and u["activo"]]

    def asignar(self, usuario_id, programa_id) -> None:
        if self.e.usuarios[usuario_id]["rol"] != "responsable_academico":  # disparador exigir_rol
            raise ReglaIncumplida("El usuario no es responsable académico.")
        self.e.asignaciones.add((usuario_id, programa_id))

    def quitar_asignacion(self, usuario_id, programa_id) -> None:
        self.e.asignaciones.discard((usuario_id, programa_id))


class InteresadosEnMemoria:
    """Imita la vista reporte_seguimiento (migraciones 26 y 30) y las barreras de la base:
    celular único, un interés por persona y convocatoria, una inscripción vigente."""

    def __init__(self, estado: Estado):
        self.e = estado

    def _nuevo_id(self) -> int:
        nuevo = self.e.siguiente_id
        self.e.siguiente_id += 1
        return nuevo

    def _fila(self, persona_id: int, convocatoria_id: int | None, futuro_id: int | None) -> FilaSeguimiento:
        p = self.e.personas[persona_id]
        interes_id, interes = next(((i, x) for i, x in self.e.intereses.items()
                                    if x["interesado"] == persona_id and x["convocatoria"] == convocatoria_id
                                    and x["futuro"] == futuro_id), (None, None))
        inscripciones = sorted(((i, s) for i, s in self.e.inscripciones.items()
                                if s["interesado"] == persona_id and s["convocatoria"] == convocatoria_id
                                and convocatoria_id is not None),
                               key=lambda par: (par[1]["retirada"] is None, par[1]["en"]), reverse=True)
        ins_id, ins = inscripciones[0] if inscripciones else (None, None)
        vigente = ins is not None and ins["retirada"] is None
        if convocatoria_id is not None:
            c = self.e.convocatorias[convocatoria_id]
            programa_id, version = c["programa"], c["datos"].numero_version
        else:
            programa_id, version = futuro_id, None
        perfil = (ins or {}).get("perfil") or (interes or {}).get("perfil")
        return FilaSeguimiento(
            persona_id, p["revision"], p["datos"], programa_id, self.e.nombres_programa[programa_id], version,
            "actual" if convocatoria_id else "futura",
            self.e.perfiles[perfil]["nombre"] if perfil else None,
            interes["estado"] if interes else None,
            "no_aplica" if convocatoria_id is None else "sin_confirmar" if ins is None
            else "confirmada" if vigente else "retirada",
            interes["creado_en"] if interes else None, ins["en"] if ins else None,
            convocatoria_id, futuro_id, interes_id, interes["revision"] if interes else None,
            interes["notas"] if interes else None, interes["perfil"] if interes else None,
            ins_id if vigente else None, ins["perfil"] if vigente else None)

    def _todas(self) -> list[FilaSeguimiento]:
        claves = {(x["interesado"], x["convocatoria"], x["futuro"]) for x in self.e.intereses.values()}
        claves |= {(s["interesado"], s["convocatoria"], None) for s in self.e.inscripciones.values()}
        return [self._fila(*c) for c in sorted(claves, key=lambda c: (c[0], c[1] or 0, c[2] or 0))]

    def listar(self, programas, filtro: FiltroSeguimiento) -> list[FilaSeguimiento]:
        def pasa(f: FilaSeguimiento) -> bool:
            return (f.programa_id in programas
                    and filtro.programa_id in (None, f.programa_id)
                    and filtro.convocatoria_id in (None, f.convocatoria_id)
                    and filtro.interes_en in (None, f.interes_en)
                    and filtro.estado_interes in (None, f.estado_interes)
                    and filtro.estado_inscripcion in (None, f.estado_inscripcion))
        return [f for f in self._todas() if pasa(f)]

    def filas_de(self, interesado_ids) -> list[FilaSeguimiento]:
        return [f for f in self._todas() if f.interesado_id in interesado_ids]

    def _guardada(self, persona_id: int) -> PersonaGuardada:
        p = self.e.personas[persona_id]
        return PersonaGuardada(persona_id, p["datos"], p["revision"], p["canal"], p["creado_en"])

    def persona(self, interesado_id) -> PersonaGuardada | None:
        return self._guardada(interesado_id) if interesado_id in self.e.personas else None

    def por_telefono(self, telefonos) -> dict[str, PersonaGuardada]:
        return {p["datos"].telefono: self._guardada(i) for i, p in self.e.personas.items()
                if p["datos"].telefono in telefonos}

    def _exigir_celular_libre(self, telefono: str, salvo_id: int | None = None) -> None:
        if any(p["datos"].telefono == telefono and i != salvo_id for i, p in self.e.personas.items()):
            raise ReglaIncumplida("Ya existe un registro con esos datos.")  # UNIQUE (telefono)

    def crear_persona(self, datos, canal) -> int:
        self._exigir_celular_libre(datos.telefono)
        persona_id = self._nuevo_id()
        self.e.personas[persona_id] = {"datos": datos, "revision": 1, "canal": canal,
                                       "creado_en": datetime(2026, 12, 1, tzinfo=UTC)}
        return persona_id

    def actualizar_persona(self, interesado_id, revision, datos) -> bool:
        p = self.e.personas[interesado_id]
        if p["revision"] != revision:
            return False
        self._exigir_celular_libre(datos.telefono, interesado_id)
        if p["datos"] != datos:  # como el disparador: solo cambia si algo cambió
            p["datos"], p["revision"] = datos, revision + 1
        return True

    def _interes(self, persona_id, convocatoria_id, futuro_id, seguimiento, perfil_id) -> int:
        if any(x["interesado"] == persona_id and x["convocatoria"] == convocatoria_id and x["futuro"] == futuro_id
               for x in self.e.intereses.values()):
            raise ReglaIncumplida("Ya existe un registro con esos datos.")  # intereses_por_convocatoria
        interes_id = self._nuevo_id()
        self.e.intereses[interes_id] = {"interesado": persona_id, "convocatoria": convocatoria_id,
                                        "futuro": futuro_id, "estado": seguimiento.estado,
                                        "notas": seguimiento.notas, "perfil": perfil_id, "revision": 1,
                                        "creado_en": datetime(2026, 12, 1, tzinfo=UTC)}
        return interes_id

    def crear_interes(self, interesado_id, convocatoria_id, seguimiento, perfil_id) -> int:
        return self._interes(interesado_id, convocatoria_id, None, seguimiento, perfil_id)

    def actualizar_interes(self, interes_id, revision, seguimiento, perfil_id) -> bool:
        x = self.e.intereses[interes_id]
        if x["revision"] != revision:
            return False
        x.update(estado=seguimiento.estado, notas=seguimiento.notas, perfil=perfil_id, revision=revision + 1)
        return True

    def confirmar_inscripcion(self, interesado_id, convocatoria_id, perfil_id, confirmado_por, momento) -> int:
        if any(s["interesado"] == interesado_id and s["convocatoria"] == convocatoria_id and s["retirada"] is None
               for s in self.e.inscripciones.values()):
            raise ReglaIncumplida("Ya existe un registro con esos datos.")  # inscripciones_vigente_unica
        inscripcion_id = self._nuevo_id()
        self.e.inscripciones[inscripcion_id] = {"interesado": interesado_id, "convocatoria": convocatoria_id,
                                                "perfil": perfil_id, "por": confirmado_por, "en": momento,
                                                "retirada": None}
        return inscripcion_id

    def cambiar_perfil_inscripcion(self, inscripcion_id, perfil_id) -> None:
        self.e.inscripciones[inscripcion_id]["perfil"] = perfil_id

    def retirar_inscripcion(self, inscripcion_id, momento) -> None:
        s = self.e.inscripciones[inscripcion_id]
        s["retirada"] = max(momento, s["en"])

    def consentir_seguimiento(self, interesado_id, origen) -> None:
        self.e.consentimientos.setdefault((interesado_id, "seguimiento"), {"origen": origen, "retirado": None})

    def perfiles(self) -> list[Perfil]:
        return [Perfil(i, p["nombre"], p["activo"]) for i, p in sorted(self.e.perfiles.items(),
                                                                         key=lambda par: par[1]["orden"])]


class UnidadEnMemoria:
    def __init__(self, base: BaseEnMemoria):
        self.base = base

    def __enter__(self):
        self._copia = copy.deepcopy(self.base.estado)
        self.cuentas = CuentasEnMemoria(self._copia)
        self.organizacion = OrganizacionEnMemoria(self._copia)
        self.sesiones = SesionesEnMemoria(self._copia)
        self.enlaces = EnlacesEnMemoria(self._copia)
        self.convocatorias = ConvocatoriasEnMemoria(self._copia)
        self.programas = ProgramasEnMemoria(self._copia)
        self.modulos = ModulosEnMemoria(self._copia)
        self.docentes = DocentesEnMemoria(self._copia)
        self.planes = PlanesEnMemoria(self._copia)
        self.medios = MediosEnMemoria(self._copia)
        self.descuentos = DescuentosEnMemoria(self._copia)
        self.pasos_inscripcion = PasosEnMemoria(self._copia.pasos_inscripcion, self._copia)
        self.pasos_titulacion = PasosEnMemoria(self._copia.pasos_titulacion, self._copia)
        self.requisitos = RequisitosEnMemoria(self._copia)
        self.perfiles = PerfilesEnMemoria(self._copia)
        self.contactos = ContactosEnMemoria(self._copia)
        self.catalogos = CatalogosEnMemoria(self._copia)
        self.archivos = ArchivosEnMemoria(self._copia)
        self.enlaces_web = EnlacesWebEnMemoria(self._copia)
        self.interesados = InteresadosEnMemoria(self._copia)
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
    convocatorias: ServiciosConvocatorias
    programas: ServiciosProgramas
    academicos: ServiciosAcademicos
    docentes: ServiciosDocentes
    planes: ServiciosPlanes
    medios_pago: ServiciosMediosPago
    descuentos: ServiciosDescuentos
    inscripcion: ServiciosInscripcion
    titulacion: ServiciosTitulacion
    perfiles: ServiciosPerfiles
    contactos: ServiciosContactos
    almacen: AlmacenEnMemoria
    archivos: ServiciosArchivos
    qr_pago: ServiciosQrPago
    enlaces: ServiciosEnlaces
    interesados: ServiciosInteresados
    planillas: ServiciosPlanillas

    def aplicacion(self, cookies_seguras: bool = False) -> FastAPI:
        aplicacion = FastAPI()
        instalar_panel(aplicacion, acceso=self.acceso, usuarios=self.usuarios,
                       convocatorias=self.convocatorias, programas=self.programas,
                       academicos=self.academicos, docentes=self.docentes,
                       planes=self.planes, medios_pago=self.medios_pago, descuentos=self.descuentos,
                       inscripcion=self.inscripcion, titulacion=self.titulacion, perfiles=self.perfiles,
                       contactos=self.contactos, archivos=self.archivos, qr_pago=self.qr_pago,
                       enlaces=self.enlaces, interesados=self.interesados, planillas=self.planillas,
                       cookies_seguras=cookies_seguras)
        return aplicacion

    def agregar_convocatoria(self, programa_id: int, version: int, **opciones) -> int:
        datos = opciones.pop("datos", None) or DatosConvocatoria(version, "Cochabamba")
        return ConvocatoriasEnMemoria(self.base.estado).agregar(programa_id, datos, **opciones)

    def agregar_docente(self, nombre: str, grado: str | None = None) -> int:
        return DocentesEnMemoria(self.base.estado).crear(DatosDocente(nombre, grado))

    def agregar_cuenta(self, banco: str = "Banco de Prueba") -> int:
        return MediosEnMemoria(self.base.estado).crear_cuenta(
            CuentaBancaria(banco, "Corriente", "1000000099", "Universidad de Prueba"))

    def agregar_descuento(self, nombre: str, porcentaje: str, perfil_id: int | None = None) -> int:
        return DescuentosEnMemoria(self.base.estado).crear(Descuento(nombre, Decimal(porcentaje), perfil_id))

    def agregar_paso(self, orden: int, instruccion: str, tipo_id: int | None = None) -> int:
        return PasosEnMemoria(self.base.estado.pasos_inscripcion, self.base.estado).crear(
            tipo_id, DatosPaso(orden, instruccion))

    def agregar_paso_titulacion(self, orden: int, instruccion: str, carrera_id: int = 1) -> int:
        return PasosEnMemoria(self.base.estado.pasos_titulacion, self.base.estado).crear(
            carrera_id, DatosPaso(orden, instruccion))

    def agregar_requisito(self, documento: str, tipo_id: int | None = None, indispensable: bool = False) -> int:
        return RequisitosEnMemoria(self.base.estado).crear(tipo_id, DatosRequisito(documento, None, None, indispensable))

    def agregar_contacto(self, nombre: str, tema: int = 1) -> int:
        return ContactosEnMemoria(self.base.estado).crear(DatosContacto(tema, nombre, None, "contacto@ucb.edu.bo"))

    def agregar_archivo(self, tipo: str, titulo: str, contenido: bytes, convocatoria_id: int | None = None,
                        vigente: bool = True) -> int:
        """Un archivo ya registrado (como si se hubiera subido antes), también en el almacén."""
        validado = validar_archivo(tipo, titulo, f"{titulo}.pdf", contenido)
        ruta = self.almacen.guardar("previos", validado.extension, contenido)
        archivo_id = ArchivosEnMemoria(self.base.estado).crear(convocatoria_id, validado, ruta)
        if not vigente:
            ArchivosEnMemoria(self.base.estado).retirar(archivo_id)
        return archivo_id

    def agregar_qr(self, contenido: bytes) -> int:
        archivo_id = self.agregar_archivo("qr_pago", "QR de pago", contenido)
        return MediosEnMemoria(self.base.estado).crear_qr(archivo_id)

    def agregar_enlace(self, tipo: str, url: str, convocatoria_id: int | None = None) -> int:
        return EnlacesWebEnMemoria(self.base.estado).crear(convocatoria_id, tipo, url)

    def modulos(self, convocatoria_id: int) -> list[Modulo]:
        return ModulosEnMemoria(self.base.estado).listar(convocatoria_id)

    def agregar_persona(self, nombres: str, telefono: str, convocatoria_id: int | None = None,
                        programa_futuro_id: int | None = None, perfil_id: int | None = None,
                        canal: str = "web", **datos) -> int:
        """Una persona que dejó sus datos en el chat, con su interés en una convocatoria
        (o en la versión futura de un programa)."""
        repo = InteresadosEnMemoria(self.base.estado)
        persona = repo.crear_persona(DatosPersona(nombres, telefono, **datos), canal)
        if convocatoria_id is not None:
            repo.crear_interes(persona, convocatoria_id, DatosSeguimiento(), perfil_id)
        if programa_futuro_id is not None:
            repo._interes(persona, None, programa_futuro_id, DatosSeguimiento(), perfil_id)
        return persona

    def inscribir(self, persona_id: int, convocatoria_id: int, perfil_id: int = 2) -> int:
        return InteresadosEnMemoria(self.base.estado).confirmar_inscripcion(
            persona_id, convocatoria_id, perfil_id, 1, self.reloj.ahora())

    def filas(self, persona_id: int) -> list[FilaSeguimiento]:
        return InteresadosEnMemoria(self.base.estado).filas_de([persona_id])


def crear_panel() -> Panel:
    base, reloj, hashes, correo = BaseEnMemoria(), RelojFijo(), HashFalso(), CorreoEnMemoria()
    enlaces = Enlaces(correo, reloj, "http://panel.prueba")
    nueva_unidad = lambda: UnidadEnMemoria(base)  # noqa: E731
    ventana = timedelta(minutes=15)
    acceso = ServiciosAcceso(nueva_unidad, hashes, reloj, enlaces,
                             LimiteDeIntentos(reloj, 5, ventana), LimiteDeIntentos(reloj, 20, ventana),
                             LimiteDeIntentos(reloj, 3, ventana))
    usuarios = ServiciosUsuarios(nueva_unidad, enlaces, reloj, frozenset({"ucb.edu.bo"}))
    almacen = AlmacenEnMemoria()
    maximo = TAMANO_MAXIMO_PRUEBAS
    return Panel(base, reloj, hashes, correo, acceso, usuarios, ServiciosConvocatorias(nueva_unidad),
                 ServiciosProgramas(nueva_unidad), ServiciosAcademicos(nueva_unidad), ServiciosDocentes(nueva_unidad),
                 ServiciosPlanes(nueva_unidad), ServiciosMediosPago(nueva_unidad), ServiciosDescuentos(nueva_unidad),
                 ServiciosInscripcion(nueva_unidad), ServiciosTitulacion(nueva_unidad), ServiciosPerfiles(nueva_unidad),
                 ServiciosContactos(nueva_unidad), almacen, ServiciosArchivos(nueva_unidad, almacen, maximo),
                 ServiciosQrPago(nueva_unidad, almacen, maximo), ServiciosEnlaces(nueva_unidad),
                 ServiciosInteresados(nueva_unidad, reloj),
                 ServiciosPlanillas(nueva_unidad, PlanillasExcel(), almacen, reloj))
