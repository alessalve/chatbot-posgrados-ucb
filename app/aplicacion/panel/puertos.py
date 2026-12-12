"""Puertos de los casos de uso del panel.

Los del chat están en app/aplicacion/puertos.py; estos se separan porque cambian
por otras razones (escrituras, sesiones, correo, planillas). Cada etapa del panel
agrega aquí solo los puertos que usa.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from types import TracebackType
from typing import Protocol, Self

from app.dominio.archivos import ArchivoValidado, TipoArchivo, TipoEnlace
from app.dominio.convocatorias import DatosConvocatoria, DatosPrograma
from app.dominio.docencia import DatosDocente, DatosModulo
from app.dominio.interesados import DatosPersona, DatosSeguimiento
from app.dominio.pagos import CuentaBancaria, Descuento, PlanDePago
from app.dominio.procedimientos import DatosContacto, DatosPaso, DatosPerfil, DatosRequisito
from app.dominio.oferta import EstadoOferta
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


# --- Etapa 2: programas y convocatorias -----------------------------------------------------


@dataclass(frozen=True)
class FilaConvocatoria:
    """Una línea del listado de convocatorias."""

    id: int
    programa_id: int
    programa: str
    numero_version: int
    estado: EstadoOferta
    fecha_inicio: date | None
    sede: str


@dataclass(frozen=True)
class Convocatoria:
    """Una convocatoria con lo que el panel necesita para editarla y publicarla."""

    id: int
    programa_id: int
    programa: str
    tipo_programa: str
    estado: EstadoOferta
    revision: int  # control de edición simultánea (migración 25)
    datos: DatosConvocatoria
    tiene_plan_de_pago: bool
    cantidad_modulos: int
    cantidad_intereses: int
    cantidad_inscripciones: int


@dataclass(frozen=True)
class Programa:
    id: int
    nombre: str
    tipo: str
    carrera: str | None  # None: programa del departamento


@dataclass(frozen=True)
class LugarDePrograma:
    """Dónde puede registrar un programa quien usa el panel: un departamento que
    coordina, o una carrera de ese departamento o de la que es responsable."""

    departamento_id: int
    carrera_id: int | None
    nombre: str


@dataclass(frozen=True)
class Persona:
    id: int
    nombre: str


@dataclass(frozen=True)
class ProgramaConResponsables:
    programa: Programa
    responsable_de_carrera: str | None  # a cargo por ser responsable de la carrera
    asignados: list[Persona]  # a cargo por asignación directa


class RepositorioConvocatorias(Protocol):
    def listar(self, programas: frozenset[int], programa_id: int | None,
               estado: EstadoOferta | None) -> list[FilaConvocatoria]: ...

    def buscar(self, convocatoria_id: int) -> Convocatoria | None: ...

    def existe_version(self, programa_id: int, numero_version: int, salvo_id: int | None = None) -> bool: ...

    def siguiente_version(self, programa_id: int) -> int: ...

    def ultima_sede(self, programa_id: int) -> str | None: ...

    def crear(self, programa_id: int, datos: DatosConvocatoria) -> int:
        """Nace en borrador."""
        ...

    def actualizar(self, convocatoria_id: int, revision: int, datos: DatosConvocatoria) -> bool:
        """False si la revisión ya no es la guardada: otra persona guardó antes."""
        ...

    def cambiar_estado(self, convocatoria_id: int, revision: int, estado: EstadoOferta) -> bool: ...

    def duplicar(self, convocatoria_id: int, numero_version: int) -> int:
        """Copia datos académicos, módulos con sus docentes y el plan de pago. Sin fechas, en borrador."""
        ...

    def eliminar(self, convocatoria_id: int) -> None: ...


class RepositorioProgramas(Protocol):
    def listar(self, programas: frozenset[int]) -> list[Programa]: ...

    def tipos(self) -> list[tuple[int, str]]: ...

    def lugares_para(self, usuario_id: int) -> list[LugarDePrograma]: ...

    def existe_nombre(self, departamento_id: int, nombre: str) -> bool: ...

    def crear(self, departamento_id: int, datos: DatosPrograma) -> int: ...

    def con_responsables(self, programas: frozenset[int]) -> list[ProgramaConResponsables]: ...

    def responsables_activos(self) -> list[Persona]: ...

    def asignar(self, usuario_id: int, programa_id: int) -> None: ...

    def quitar_asignacion(self, usuario_id: int, programa_id: int) -> None: ...


class UnidadDeTrabajoConvocatorias(UnidadDeTrabajo, Protocol):
    convocatorias: RepositorioConvocatorias
    programas: RepositorioProgramas


NuevaUnidadConvocatorias = Callable[[], UnidadDeTrabajoConvocatorias]


# --- Etapa 3: información académica ------------------------------------------------------------


@dataclass(frozen=True)
class Modulo:
    """Un elemento del contenido académico de una convocatoria, con sus docentes."""

    id: int
    convocatoria_id: int
    orden: int
    tipo: str  # nombre del tipo en el catálogo (Módulo, Diplomado, Trabajo final)
    datos: DatosModulo  # incluye los ids de sus docentes
    nombres_docentes: list[str]


@dataclass(frozen=True)
class Docente:
    id: int
    datos: DatosDocente
    modulos: list[str]  # dónde dicta: «Programa · versión N · Módulo»


class RepositorioModulos(Protocol):
    def listar(self, convocatoria_id: int) -> list[Modulo]: ...

    def buscar(self, modulo_id: int) -> Modulo | None: ...

    def tipos(self) -> list[tuple[int, str]]: ...

    def agregar(self, convocatoria_id: int, datos: DatosModulo) -> int:
        """Al final del contenido (orden siguiente), con sus docentes."""
        ...

    def actualizar(self, modulo_id: int, datos: DatosModulo) -> None:
        """Datos y docentes: los docentes quedan exactamente los de `datos`."""
        ...

    def intercambiar(self, modulo_id: int, otro_id: int) -> None:
        """Intercambia el orden de dos módulos de la misma convocatoria."""
        ...

    def eliminar(self, modulo_id: int) -> None:
        """Lo borra y corre los siguientes un lugar, para que el orden quede sin huecos."""
        ...


class RepositorioDocentes(Protocol):
    def listar(self, busqueda: str | None) -> list[Docente]:
        """Por nombre, sin distinguir mayúsculas ni tildes."""
        ...

    def buscar(self, docente_id: int) -> Docente | None: ...

    def existe_nombre(self, nombre: str, salvo_id: int | None = None) -> bool: ...

    def existentes(self, ids: tuple[int, ...]) -> set[int]: ...

    def crear(self, datos: DatosDocente) -> int: ...

    def actualizar(self, docente_id: int, datos: DatosDocente) -> None: ...

    def eliminar(self, docente_id: int) -> None: ...


class UnidadDeTrabajoAcademico(UnidadDeTrabajo, Protocol):
    convocatorias: RepositorioConvocatorias  # para el alcance y el estado de la convocatoria
    modulos: RepositorioModulos
    docentes: RepositorioDocentes


NuevaUnidadAcademico = Callable[[], UnidadDeTrabajoAcademico]


# --- Etapa 4: pagos y descuentos -----------------------------------------------------------------


@dataclass(frozen=True)
class MedioDePago:
    """Un medio institucional: una cuenta bancaria o un QR (la imagen es un archivo de
    tipo qr_pago, etapa 6)."""

    id: int
    tipo: str  # cuenta_bancaria o qr
    cuenta: CuentaBancaria | None
    habilitado: bool
    archivo_id: int | None = None  # el QR


@dataclass(frozen=True)
class DescuentoGuardado:
    id: int
    datos: Descuento
    perfil: str | None  # nombre del perfil; None: para todos
    perfil_activo: bool  # un perfil desactivado no recibe descuentos en el chat


@dataclass(frozen=True)
class Perfil:
    id: int
    nombre: str
    activo: bool


class RepositorioPlanes(Protocol):
    def buscar(self, convocatoria_id: int) -> PlanDePago | None: ...

    def guardar(self, convocatoria_id: int, plan: PlanDePago) -> None:
        """Crea el plan o lo reemplaza: cada convocatoria tiene uno."""
        ...

    def eliminar(self, convocatoria_id: int) -> None: ...


class RepositorioMediosPago(Protocol):
    def listar(self) -> list[MedioDePago]: ...

    def buscar(self, medio_id: int) -> MedioDePago | None: ...

    def crear_cuenta(self, cuenta: CuentaBancaria) -> int: ...

    def crear_qr(self, archivo_id: int) -> int:
        """Habilitado. El archivo debe ser de tipo qr_pago (FK medios_pago_archivo_qr)."""
        ...

    def actualizar_cuenta(self, medio_id: int, cuenta: CuentaBancaria) -> None: ...

    def habilitar(self, medio_id: int, habilitado: bool) -> None: ...

    def eliminar(self, medio_id: int) -> None: ...


class RepositorioDescuentos(Protocol):
    def listar(self) -> list[DescuentoGuardado]: ...

    def buscar(self, descuento_id: int) -> DescuentoGuardado | None: ...

    def existe_nombre(self, nombre: str, salvo_id: int | None = None) -> bool:
        """Sin distinguir mayúsculas."""
        ...

    def perfiles(self) -> list[Perfil]: ...

    def crear(self, descuento: Descuento) -> int: ...

    def actualizar(self, descuento_id: int, descuento: Descuento) -> None: ...

    def eliminar(self, descuento_id: int) -> None: ...


class UnidadDeTrabajoPagos(UnidadDeTrabajo, Protocol):
    convocatorias: RepositorioConvocatorias  # para el alcance y el estado de la convocatoria
    planes: RepositorioPlanes
    medios: RepositorioMediosPago
    descuentos: RepositorioDescuentos


NuevaUnidadPagos = Callable[[], UnidadDeTrabajoPagos]


# --- Inscripción, titulación, perfiles y contactos (etapa 5) ------------------------------------


@dataclass(frozen=True)
class PasoGuardado:
    id: int
    alcance: int | None  # inscripción: tipo de programa (None: los generales); titulación: carrera
    datos: DatosPaso


@dataclass(frozen=True)
class RequisitoGuardado:
    id: int
    tipo_programa_id: int | None  # None: los generales
    datos: DatosRequisito


@dataclass(frozen=True)
class PerfilGuardado:
    id: int
    codigo: str  # fijo: el chat reconoce algunos perfiles por su código
    datos: DatosPerfil
    orden: int
    activo: bool


@dataclass(frozen=True)
class ContactoGuardado:
    id: int
    datos: DatosContacto
    tema: str  # «Titulación», «Administrativo»


class RepositorioPasos(Protocol):
    """Los pasos de inscripción (alcance: tipo de programa) o de titulación (alcance: carrera)."""

    def listar(self, alcance: int | None) -> list[PasoGuardado]:
        """Por número de orden."""
        ...

    def buscar(self, paso_id: int) -> PasoGuardado | None: ...

    def existe_orden(self, alcance: int | None, orden: int, salvo_id: int | None = None) -> bool: ...

    def crear(self, alcance: int | None, datos: DatosPaso) -> int: ...

    def actualizar(self, paso_id: int, datos: DatosPaso) -> None: ...

    def eliminar(self, paso_id: int) -> None: ...


class RepositorioRequisitos(Protocol):
    def listar(self, tipo_programa_id: int | None) -> list[RequisitoGuardado]:
        """En el orden en que se registraron: así los publica el chat."""
        ...

    def buscar(self, requisito_id: int) -> RequisitoGuardado | None: ...

    def existe_documento(self, tipo_programa_id: int | None, documento: str, salvo_id: int | None = None) -> bool:
        """Sin distinguir mayúsculas."""
        ...

    def crear(self, tipo_programa_id: int | None, datos: DatosRequisito) -> int: ...

    def actualizar(self, requisito_id: int, datos: DatosRequisito) -> None: ...

    def eliminar(self, requisito_id: int) -> None: ...


class RepositorioPerfiles(Protocol):
    def listar(self) -> list[PerfilGuardado]:
        """Por orden: así los ofrece el chat."""
        ...

    def buscar(self, perfil_id: int) -> PerfilGuardado | None: ...

    def existe_nombre(self, nombre: str, salvo_id: int | None = None) -> bool:
        """Sin distinguir mayúsculas."""
        ...

    def existe_codigo(self, codigo: str) -> bool: ...

    def crear(self, codigo: str, datos: DatosPerfil) -> int:
        """Al final de la lista y activo."""
        ...

    def actualizar(self, perfil_id: int, datos: DatosPerfil) -> None: ...

    def activar(self, perfil_id: int, activo: bool) -> None: ...

    def intercambiar(self, perfil_id: int, otro_id: int) -> None:
        """Intercambia el orden de dos perfiles."""
        ...


class RepositorioContactos(Protocol):
    def listar(self) -> list[ContactoGuardado]:
        """Por tema y en el orden en que se registraron: así los publica el chat."""
        ...

    def buscar(self, contacto_id: int) -> ContactoGuardado | None: ...

    def temas(self) -> list[tuple[int, str]]: ...

    def crear(self, datos: DatosContacto) -> int: ...

    def actualizar(self, contacto_id: int, datos: DatosContacto) -> None: ...

    def eliminar(self, contacto_id: int) -> None: ...


class RepositorioCatalogosInscripcion(Protocol):
    def tipos_programa(self) -> list[tuple[int, str]]: ...

    def tipo_diplomado(self) -> int | None:
        """El tipo de programa con el que se titula vía diplomado."""
        ...

    def carreras(self) -> list[tuple[int, str]]: ...

    def plantillas(self) -> list[tuple[int, str]]:
        """Las plantillas vigentes (id, título), para ligarlas a un requisito."""
        ...


class UnidadDeTrabajoInscripcion(UnidadDeTrabajo, Protocol):
    pasos_inscripcion: RepositorioPasos
    pasos_titulacion: RepositorioPasos
    requisitos: RepositorioRequisitos
    perfiles: RepositorioPerfiles
    contactos: RepositorioContactos
    catalogos: RepositorioCatalogosInscripcion


NuevaUnidadInscripcion = Callable[[], UnidadDeTrabajoInscripcion]


# --- Etapa 6: archivos y enlaces ----------------------------------------------------------------


class AlmacenArchivos(Protocol):
    """Dónde se guardan los archivos subidos: la carpeta almacenamiento/ en producción,
    un diccionario en las pruebas. El nombre en disco lo genera el almacén, nunca la
    persona que sube el archivo."""

    def guardar(self, carpeta: str, extension: str, contenido: bytes) -> str:
        """Guarda el contenido con un nombre nuevo y devuelve su ruta relativa."""
        ...

    def descartar(self, ruta: str) -> None:
        """Borra un archivo recién guardado cuya transacción no se confirmó."""
        ...

    def leer(self, ruta: str) -> bytes | None:
        """El contenido, o None si el archivo físico ya no está."""
        ...

    def descartar_carpeta(self, carpeta: str) -> None:
        """Borra los archivos de una carpeta: la planilla pendiente anterior (etapa 7)."""
        ...


@dataclass(frozen=True)
class ArchivoGuardado:
    id: int
    convocatoria_id: int | None  # None: institucional
    tipo: TipoArchivo
    titulo: str
    nombre_archivo: str  # nombre de descarga
    tipo_mime: str
    tamano_bytes: int
    hash_sha256: str
    ruta: str  # relativa al almacén; la genera el sistema
    vigente: bool
    subido_en: datetime | None = None


@dataclass(frozen=True)
class EnlaceRegistrado:
    """Un enlace que publica el chat (formulario, normas) o que se envía a los inscritos
    (grupo de WhatsApp). No confundir con los enlaces de acceso de un solo uso."""

    id: int
    convocatoria_id: int | None
    tipo: TipoEnlace
    url: str
    vigente: bool


class RepositorioArchivos(Protocol):
    def listar(self, convocatoria_id: int | None) -> list[ArchivoGuardado]:
        """Los de la convocatoria (None: los institucionales), vigentes y retirados, los
        más recientes primero."""
        ...

    def buscar(self, archivo_id: int) -> ArchivoGuardado | None: ...

    def buscar_por_hash(self, convocatoria_id: int | None, hash_sha256: str) -> ArchivoGuardado | None:
        """El mismo contenido ya subido en ese lugar (UNIQUE convocatoria_id, hash_sha256)."""
        ...

    def vigentes(self, convocatoria_id: int | None, tipo: TipoArchivo) -> list[ArchivoGuardado]: ...

    def crear(self, convocatoria_id: int | None, archivo: ArchivoValidado, ruta: str) -> int: ...

    def retirar(self, archivo_id: int) -> None:
        """vigente = false. Nunca se borra: el archivo físico se conserva."""
        ...

    def reactivar(self, archivo_id: int, titulo: str) -> None: ...

    def trasladar_referencias(self, anterior_id: int, nuevo_id: int) -> None:
        """Los requisitos y los medios de pago que usaban el anterior pasan al nuevo."""
        ...

    def requisitos_que_usan(self, archivo_id: int) -> list[str]:
        """Los documentos (requisitos) que llevan esta plantilla."""
        ...

    def medios_que_usan(self, archivo_id: int) -> list[int]:
        """Los medios de pago cuyo QR es este archivo."""
        ...


class RepositorioEnlacesWeb(Protocol):
    def vigente(self, convocatoria_id: int | None, tipo: TipoEnlace) -> EnlaceRegistrado | None: ...

    def crear(self, convocatoria_id: int | None, tipo: TipoEnlace, url: str) -> int:
        """Vigente. Debe haberse retirado antes el que estaba (índice enlaces_vigente_unico)."""
        ...

    def retirar(self, enlace_id: int) -> None:
        """vigente = false. No se borra: los envíos de invitaciones registran qué enlace se mandó."""
        ...


class UnidadDeTrabajoArchivos(UnidadDeTrabajo, Protocol):
    convocatorias: RepositorioConvocatorias  # para el alcance de los archivos de una convocatoria
    archivos: RepositorioArchivos
    enlaces_web: RepositorioEnlacesWeb
    medios: RepositorioMediosPago  # el QR es el archivo de un medio de pago


NuevaUnidadArchivos = Callable[[], UnidadDeTrabajoArchivos]


# --- Etapa 7: interesados, inscripciones y planillas ---------------------------------------


@dataclass(frozen=True)
class FilaSeguimiento:
    """Una fila de la vista reporte_seguimiento: una persona en una convocatoria (o en la
    versión futura de un programa), con su seguimiento y su inscripción vigente."""

    interesado_id: int
    revision_interesado: int
    persona: DatosPersona
    programa_id: int
    programa: str
    numero_version: int | None  # None: interés en una versión futura
    interes_en: str  # actual | futura
    perfil: str | None
    estado_interes: str | None  # None: inscrita sin haber registrado un interés
    estado_inscripcion: str  # sin_confirmar | confirmada | retirada | no_aplica
    interes_registrado_en: datetime | None
    confirmado_en: datetime | None
    convocatoria_id: int | None
    programa_futuro_id: int | None
    interes_id: int | None
    revision_interes: int | None
    notas: str | None
    perfil_interes_id: int | None
    inscripcion_id: int | None  # la vigente
    perfil_inscripcion_id: int | None


@dataclass(frozen=True)
class FiltroSeguimiento:
    programa_id: int | None = None
    convocatoria_id: int | None = None
    interes_en: str | None = None  # actual | futura
    estado_interes: str | None = None
    estado_inscripcion: str | None = None


@dataclass(frozen=True)
class PersonaGuardada:
    id: int
    datos: DatosPersona
    revision: int
    canal_origen: str
    creado_en: datetime | None = None


class RepositorioInteresados(Protocol):
    def listar(self, programas: frozenset[int], filtro: FiltroSeguimiento) -> list[FilaSeguimiento]: ...

    def filas_de(self, interesado_ids: list[int]) -> list[FilaSeguimiento]: ...

    def persona(self, interesado_id: int) -> PersonaGuardada | None: ...

    def por_telefono(self, telefonos: list[str]) -> dict[str, PersonaGuardada]: ...

    def crear_persona(self, datos: DatosPersona, canal: str) -> int: ...

    def actualizar_persona(self, interesado_id: int, revision: int, datos: DatosPersona) -> bool: ...

    def crear_interes(self, interesado_id: int, convocatoria_id: int, seguimiento: DatosSeguimiento,
                      perfil_id: int | None) -> int: ...

    def actualizar_interes(self, interes_id: int, revision: int, seguimiento: DatosSeguimiento,
                           perfil_id: int | None) -> bool: ...

    def confirmar_inscripcion(self, interesado_id: int, convocatoria_id: int, perfil_id: int,
                              confirmado_por: int, momento: datetime) -> int: ...

    def cambiar_perfil_inscripcion(self, inscripcion_id: int, perfil_id: int) -> None: ...

    def retirar_inscripcion(self, inscripcion_id: int, momento: datetime) -> None: ...

    def consentir_seguimiento(self, interesado_id: int, origen: str) -> None: ...

    def perfiles(self) -> list[Perfil]: ...


class UnidadDeTrabajoInteresados(UnidadDeTrabajo, Protocol):
    convocatorias: RepositorioConvocatorias  # alcance de la convocatoria de un interés
    programas: RepositorioProgramas  # para los filtros
    interesados: RepositorioInteresados


NuevaUnidadInteresados = Callable[[], UnidadDeTrabajoInteresados]


@dataclass(frozen=True)
class Formula:
    """Una celda con fórmula en la planilla subida. Nunca se evalúa: la fila es un error."""

    texto: str


Celda = str | Formula | None


@dataclass(frozen=True)
class ColumnaPlanilla:
    clave: str
    titulo: str
    editable: bool = False  # se marca con color y queda desbloqueada
    oculta: bool = False  # id y revisión: protegidas y ocultas
    solo_filas_nuevas: bool = False  # nombre y celular: se escriben solo en una fila nueva
    ancho: int = 18


@dataclass(frozen=True)
class HojaPlanilla:
    """Una hoja para descargar: una convocatoria o la versión futura de un programa."""

    nombre: str
    titulo: str
    convocatoria_id: int | None
    programa_futuro_id: int | None
    filas: list[dict[str, str | None]]


@dataclass(frozen=True)
class HojaLeida:
    nombre: str
    convocatoria_id: int | None
    programa_futuro_id: int | None
    filas: list[tuple[int, dict[str, Celda]]]  # (número de fila en Excel, celdas por clave)


class Planillas(Protocol):
    """Escribe y lee la planilla de seguimiento (.xlsx con openpyxl)."""

    def escribir(self, columnas: list[ColumnaPlanilla], hojas: list[HojaPlanilla],
                 instrucciones: list[str]) -> bytes: ...

    def leer(self, contenido: bytes, columnas: list[ColumnaPlanilla], maximo_filas: int) -> list[HojaLeida]: ...
