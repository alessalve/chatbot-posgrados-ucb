"""Planilla de seguimiento (panel, etapa 7): descargar, editar en Excel y volver a subir.

Descargar: una hoja por convocatoria (o por programa, para el interés en una versión
futura), con las filas del filtro actual. Las columnas de id y revisión van ocultas y
protegidas; las editables, marcadas con color. Una hoja «Instrucciones» explica qué se
puede cambiar.

Subir, en dos pasos:
1. **Vista previa.** Se lee el archivo (sin evaluar fórmulas) y cada fila queda como:
   cambiará, nueva, sin cambios, conflicto o error. No se guarda nada todavía.
2. **Confirmar.** Se vuelve a calcular todo contra la base de ese momento y se aplican
   solo las filas válidas, en una transacción.

Conflicto: alguien cambió esa parte de la fila desde la descarga (su revisión ya no es
la de la planilla). Se respeta el cambio más reciente y la fila no se aplica.
Idempotencia: subir dos veces el mismo archivo no duplica nada: las filas ya aplicadas
quedan «sin cambios» (por la revisión) y las personas nuevas se reconocen por el celular.
"""

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from app.aplicacion.panel.interesados import perfil_activo
from app.aplicacion.panel.puertos import (
    AlmacenArchivos,
    ColumnaPlanilla,
    FilaSeguimiento,
    FiltroSeguimiento,
    Formula,
    HojaLeida,
    HojaPlanilla,
    NuevaUnidadInteresados,
    Perfil,
    Planillas,
    Reloj,
    UnidadDeTrabajoInteresados,
)
from app.dominio.errores import NoEncontrado, ReglaIncumplida
from app.dominio.interesados import (
    ESTADOS_INTERES,
    ZONA_BOLIVIA,
    DatosPersona,
    DatosSeguimiento,
    leer_estado,
    leer_si_no,
    mismo_texto,
)
from app.dominio.seguridad import Usuario

MAXIMO_FILAS = 5000
CARPETA = "planillas"

COLUMNAS = [
    ColumnaPlanilla("nombres", "Nombres", solo_filas_nuevas=True, ancho=22),
    ColumnaPlanilla("apellidos", "Apellidos", editable=True, ancho=22),
    ColumnaPlanilla("telefono", "Celular", solo_filas_nuevas=True, ancho=16),
    ColumnaPlanilla("correo", "Correo", editable=True, ancho=28),
    ColumnaPlanilla("pais", "País", editable=True, ancho=14),
    ColumnaPlanilla("departamento", "Departamento de residencia", editable=True, ancho=20),
    ColumnaPlanilla("lugar_titulacion", "Lugar de titulación", editable=True, ancho=22),
    ColumnaPlanilla("perfil", "Perfil", editable=True, ancho=24),
    ColumnaPlanilla("estado", "Estado del interés", editable=True, ancho=16),
    ColumnaPlanilla("notas", "Notas", editable=True, ancho=40),
    ColumnaPlanilla("inscrita", "Inscripción confirmada (sí/no)", editable=True, ancho=16),
    ColumnaPlanilla("inscrita_el", "Inscrita el", ancho=12),
    ColumnaPlanilla("registrado_el", "Interés registrado el", ancho=12),
    ColumnaPlanilla("id_persona", "id", oculta=True),
    ColumnaPlanilla("rev_persona", "revisión", oculta=True),
    ColumnaPlanilla("id_interes", "id interés", oculta=True),
    ColumnaPlanilla("rev_interes", "revisión interés", oculta=True),
    ColumnaPlanilla("inscripcion", "inscripción al descargar", oculta=True),
]
CAMPOS_PERSONA = {
    "apellidos": "Apellidos", "correo": "Correo", "pais": "País",
    "departamento_residencia": "Departamento de residencia", "lugar_titulacion": "Lugar de titulación",
}
COLUMNA_DE_CAMPO = {"departamento_residencia": "departamento"}

INSTRUCCIONES = [
    "Planilla de seguimiento de personas interesadas.",
    "Contiene datos personales: guárdala en un lugar seguro y no la compartas.",
    "Puedes cambiar las columnas de color: apellidos, correo, país, departamento, lugar de titulación, "
    "perfil, estado del interés, notas e inscripción confirmada.",
    "El nombre y el celular de una persona registrada se cambian en su ficha del panel.",
    "Estado del interés: Nuevo, Contactado o Descartado.",
    "Inscripción confirmada: escribe «sí» para inscribir (con su perfil) o «no» para retirar la inscripción.",
    "Para agregar a alguien, escribe una fila nueva al final de la hoja de su convocatoria, con nombre y celular.",
    "No escribas fórmulas: una celda con fórmula no se aplica.",
    "Al subirla, el panel muestra qué va a cambiar antes de guardar. Si alguien cambió la misma fila "
    "después de tu descarga, esa fila queda como conflicto y no se aplica.",
]

Estado = str  # cambiara | nueva | sin_cambios | conflicto | error
NOMBRES_ESTADO = {"cambiara": "Cambiará", "nueva": "Nueva", "sin_cambios": "Sin cambios",
                  "conflicto": "Conflicto", "error": "Error"}


@dataclass
class Operacion:
    """Lo que se aplicará de una fila válida."""

    interesado_id: int | None = None
    persona_nueva: DatosPersona | None = None
    persona: tuple[int, DatosPersona] | None = None  # (revisión, datos)
    interes_nuevo: tuple[DatosSeguimiento, int | None] | None = None  # (seguimiento, perfil)
    interes: tuple[int, int, DatosSeguimiento, int | None] | None = None  # (id, revisión, seguimiento, perfil)
    confirmar: int | None = None  # perfil
    cambiar_perfil: tuple[int, int] | None = None  # (inscripción, perfil)
    retirar: int | None = None  # inscripción


@dataclass
class ResultadoFila:
    hoja: str
    fila: int
    persona: str
    estado: Estado
    detalle: list[str] = field(default_factory=list)
    convocatoria_id: int | None = None
    operacion: Operacion | None = None

    @property
    def nombre_estado(self) -> str:
        return NOMBRES_ESTADO[self.estado]


@dataclass(frozen=True)
class VistaPrevia:
    ruta: str
    filas: list[ResultadoFila]

    @property
    def resumen(self) -> dict[str, int]:
        cuenta = Counter(f.estado for f in self.filas)
        return {estado: cuenta.get(estado, 0) for estado in NOMBRES_ESTADO}

    @property
    def aplicables(self) -> int:
        return sum(1 for f in self.filas if f.estado in ("cambiara", "nueva"))


class ErrorDeFila(Exception):
    def __init__(self, estado: Estado, motivo: str):
        super().__init__(motivo)
        self.estado, self.motivo = estado, motivo


def _fecha(momento: datetime | None) -> str | None:
    return momento.astimezone(ZONA_BOLIVIA).strftime("%d/%m/%Y") if momento else None


def huella_inscripcion(fila: FilaSeguimiento) -> str:
    """Cómo estaba la inscripción al descargar: id y perfil de la vigente, o vacío."""
    return f"{fila.inscripcion_id or ''}:{fila.perfil_inscripcion_id or ''}"


def nombre_de_hoja(fila: FilaSeguimiento, usados: set[str]) -> str:
    """Excel admite 31 caracteres y no admite []:*?/\\ en el nombre de una hoja."""
    prefijo = f"V{fila.numero_version} " if fila.numero_version else "Futura "
    limpio = "".join(c for c in fila.programa if c not in "[]:*?/\\")
    base = (prefijo + limpio.removeprefix("Diplomado en ").removeprefix("Maestría en "))[:28].strip()
    nombre, n = base, 2
    while nombre.casefold() in usados:
        nombre, n = f"{base[:26]} {n}", n + 1
    usados.add(nombre.casefold())
    return nombre


def fila_para_descargar(fila: FilaSeguimiento) -> dict[str, str | None]:
    p = fila.persona
    return {
        "nombres": p.nombres, "apellidos": p.apellidos, "telefono": p.telefono, "correo": p.correo,
        "pais": p.pais, "departamento": p.departamento_residencia, "lugar_titulacion": p.lugar_titulacion,
        "perfil": fila.perfil,
        "estado": ESTADOS_INTERES.get(fila.estado_interes or "", None),
        "notas": fila.notas,
        "inscrita": ("sí" if fila.inscripcion_id else "no") if fila.convocatoria_id else None,
        "inscrita_el": _fecha(fila.confirmado_en) if fila.inscripcion_id else None,
        "registrado_el": _fecha(fila.interes_registrado_en),
        "id_persona": str(fila.interesado_id), "rev_persona": str(fila.revision_interesado),
        "id_interes": str(fila.interes_id) if fila.interes_id else None,
        "rev_interes": str(fila.revision_interes) if fila.revision_interes else None,
        "inscripcion": huella_inscripcion(fila),
    }


def _texto(celdas: dict, clave: str) -> str | None:
    valor = celdas.get(clave)
    if isinstance(valor, Formula):
        titulo = next(c.titulo for c in COLUMNAS if c.clave == clave)
        raise ErrorDeFila("error", f"La celda «{titulo}» tiene una fórmula: escribe el valor, no una fórmula.")
    return valor.strip() if isinstance(valor, str) and valor.strip() else None


def _entero(celdas: dict, clave: str) -> int | None:
    texto = _texto(celdas, clave)
    if texto is None:
        return None
    try:
        return int(float(texto))
    except ValueError:
        raise ErrorDeFila("error", "Se modificaron las columnas ocultas de la fila: descarga la planilla de nuevo.")


def _telefono(valor) -> str | None:
    """El celular normalizado, o None si no se puede leer."""
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        return DatosPersona("x", valor).validados().telefono
    except ReglaIncumplida:
        return None


def _perfil(perfiles: list[Perfil], nombre: str | None) -> int | None:
    if nombre is None:
        return None
    for perfil in perfiles:
        if mismo_texto(perfil.nombre, nombre):
            return perfil.id
    raise ErrorDeFila("error", f"El perfil «{nombre}» no existe. Usa uno de: "
                               f"{', '.join(p.nombre for p in perfiles if p.activo)}.")


def _validar(funcion: Callable):
    try:
        return funcion()
    except ReglaIncumplida as error:
        raise ErrorDeFila("error", error.mensaje)


class ServiciosPlanillas:
    def __init__(self, nueva_unidad: NuevaUnidadInteresados, planillas: Planillas, almacen: AlmacenArchivos,
                 reloj: Reloj):
        self.nueva_unidad = nueva_unidad
        self.planillas = planillas
        self.almacen = almacen
        self.reloj = reloj

    # --- Descargar --------------------------------------------------------------------------

    def descargar(self, actor: Usuario, filtro: FiltroSeguimiento) -> bytes:
        actor.exigir_permiso("ver_interesados")
        with self.nueva_unidad() as unidad:
            filas = unidad.interesados.listar(actor.programas, filtro)
        grupos: dict[tuple, list[FilaSeguimiento]] = defaultdict(list)
        for fila in filas:
            grupos[(fila.convocatoria_id, fila.programa_futuro_id)].append(fila)
        usados: set[str] = set()
        hojas = []
        for (convocatoria_id, futuro_id), grupo in grupos.items():
            primera = grupo[0]
            titulo = (f"{primera.programa} (versión {primera.numero_version})" if convocatoria_id
                      else f"{primera.programa} (versión futura)")
            hojas.append(HojaPlanilla(nombre_de_hoja(primera, usados), titulo, convocatoria_id, futuro_id,
                                      [fila_para_descargar(f) for f in grupo]))
        if not hojas:
            raise ReglaIncumplida("No hay personas con ese filtro: no hay nada que descargar.")
        return self.planillas.escribir(COLUMNAS, hojas, INSTRUCCIONES)

    # --- Subir ---------------------------------------------------------------------------------

    def vista_previa(self, actor: Usuario, contenido: bytes) -> VistaPrevia:
        """Guarda el archivo (para confirmarlo después) y muestra qué haría, sin aplicar nada."""
        actor.exigir_permiso("importar_planillas")
        if not contenido:
            raise ReglaIncumplida("Elige la planilla: el archivo que llegó está vacío.")
        hojas = self.planillas.leer(contenido, COLUMNAS, MAXIMO_FILAS)
        with self.nueva_unidad() as unidad:
            filas = self._evaluar(unidad, actor, hojas)
        carpeta = f"{CARPETA}/{actor.id}"
        self.almacen.descartar_carpeta(carpeta)  # una sola planilla pendiente por persona
        return VistaPrevia(self.almacen.guardar(carpeta, "xlsx", contenido), filas)

    def confirmar(self, actor: Usuario, ruta: str) -> VistaPrevia:
        """Recalcula contra la base actual y aplica las filas válidas, todas juntas."""
        actor.exigir_permiso("importar_planillas")
        contenido = self.almacen.leer(self._ruta_propia(actor, ruta))
        if contenido is None:
            raise NoEncontrado("La planilla ya se aplicó o se descartó. Súbela de nuevo.")
        hojas = self.planillas.leer(contenido, COLUMNAS, MAXIMO_FILAS)
        with self.nueva_unidad() as unidad:
            filas = self._evaluar(unidad, actor, hojas)
            ahora = self.reloj.ahora()
            for fila in filas:
                if fila.estado in ("cambiara", "nueva"):
                    self._aplicar(unidad, actor, fila, ahora)
            unidad.confirmar()
        self.almacen.descartar(ruta)
        return VistaPrevia(ruta, filas)

    def descartar(self, actor: Usuario, ruta: str) -> None:
        actor.exigir_permiso("importar_planillas")
        self.almacen.descartar(self._ruta_propia(actor, ruta))

    @staticmethod
    def _ruta_propia(actor: Usuario, ruta: str) -> str:
        """La ruta viaja en el formulario: solo se acepta la que el almacén le dio a esta
        persona (su carpeta, un nombre sin barras ni puntos de más)."""
        carpeta, _, nombre = ruta.rpartition("/")
        base, _, extension = nombre.partition(".")
        if carpeta != f"{CARPETA}/{actor.id}" or extension != "xlsx" or not base.isalnum():
            raise NoEncontrado("La planilla ya se aplicó o se descartó. Súbela de nuevo.")
        return ruta

    # --- Evaluación ----------------------------------------------------------------------------

    def _evaluar(self, unidad: UnidadDeTrabajoInteresados, actor: Usuario,
                 hojas: list[HojaLeida]) -> list[ResultadoFila]:
        perfiles = unidad.interesados.perfiles()
        # Las filas nuevas se reconocen por el celular: si ya está registrado, es esa persona.
        telefonos = [t for h in hojas for _, c in h.filas
                     if not c.get("id_persona") and (t := _telefono(c.get("telefono")))]
        registradas = unidad.interesados.por_telefono(telefonos) if telefonos else {}
        ids = {int(i) for h in hojas for _, celdas in h.filas
               if isinstance(i := celdas.get("id_persona"), str) and i.strip().isdigit()}
        ids |= {p.id for p in registradas.values()}
        actuales = {(f.interesado_id, f.convocatoria_id, f.programa_futuro_id): f
                    for f in unidad.interesados.filas_de(sorted(ids))}

        resultados: list[ResultadoFila] = []
        for hoja in hojas:
            alcance = self._alcance_de_hoja(unidad, actor, hoja)
            for numero, celdas in hoja.filas:
                resultado = ResultadoFila(hoja.nombre, numero, _mostrar(celdas), "sin_cambios",
                                          convocatoria_id=hoja.convocatoria_id)
                try:
                    if alcance:
                        raise ErrorDeFila("error", alcance)
                    if _texto(celdas, "id_persona") is None:
                        self._fila_nueva(resultado, hoja, celdas, perfiles, registradas, actuales)
                    else:
                        self._fila_existente(resultado, hoja, celdas, perfiles, actuales)
                except ErrorDeFila as error:
                    resultado.estado, resultado.detalle, resultado.operacion = error.estado, [error.motivo], None
                if resultado.estado != "vacia":
                    resultados.append(resultado)
        _marcar_repetidas(resultados)
        return resultados

    @staticmethod
    def _alcance_de_hoja(unidad: UnidadDeTrabajoInteresados, actor: Usuario, hoja: HojaLeida) -> str | None:
        """Un motivo de error para toda la hoja, o None si se puede procesar."""
        if hoja.convocatoria_id:
            convocatoria = unidad.convocatorias.buscar(hoja.convocatoria_id)
            programa_id = convocatoria.programa_id if convocatoria else None
        else:
            programa_id = hoja.programa_futuro_id
        if programa_id is None and not hoja.convocatoria_id:
            return "Esta hoja no es de la planilla descargada del panel."
        if programa_id not in actor.programas:
            return "La hoja es de una convocatoria que no existe o no está a tu cargo."
        return None

    def _fila_existente(self, r: ResultadoFila, hoja: HojaLeida, celdas: dict, perfiles: list[Perfil],
                        actuales: dict) -> None:
        interesado_id = _entero(celdas, "id_persona")
        actual: FilaSeguimiento | None = actuales.get((interesado_id, hoja.convocatoria_id, hoja.programa_futuro_id))
        if actual is None:
            raise ErrorDeFila("error", "La fila no corresponde a esta hoja o la persona ya no está registrada.")
        r.persona = _nombre(actual.persona)
        p = actual.persona
        nombre_escrito, celular_escrito = _texto(celdas, "nombres"), _texto(celdas, "telefono")
        if (nombre_escrito is not None and not mismo_texto(nombre_escrito, p.nombres)) or (
                celular_escrito is not None and _telefono(celular_escrito) != p.telefono):
            raise ErrorDeFila("error", "El nombre y el celular se cambian en la ficha de la persona, no en la planilla.")

        deseada = _validar(lambda: DatosPersona(
            p.nombres, p.telefono, _texto(celdas, "apellidos"), _texto(celdas, "correo"), _texto(celdas, "pais"),
            _texto(celdas, "departamento"), _texto(celdas, "lugar_titulacion")).validados())
        seguimiento = _validar(lambda: DatosSeguimiento(leer_estado(_texto(celdas, "estado")),
                                                        _texto(celdas, "notas")).validados())
        perfil_id = _perfil(perfiles, _texto(celdas, "perfil"))
        inscrita = self._inscrita(hoja, celdas)

        op = Operacion(interesado_id=interesado_id)
        cambios: list[str] = []
        conflictos: list[str] = []

        cambios_persona = [nombre for campo, nombre in CAMPOS_PERSONA.items()
                           if getattr(deseada, campo) != getattr(p, campo)]
        if cambios_persona:
            cambios += cambios_persona
            op.persona = (actual.revision_interesado, deseada)
            if _entero(celdas, "rev_persona") != actual.revision_interesado:
                conflictos.append("sus datos personales")

        perfil_del_interes = actual.perfil_interes_id if actual.inscripcion_id else (perfil_id or actual.perfil_interes_id)
        cambio_seguimiento = []
        if seguimiento.estado != (actual.estado_interes or "nuevo"):
            cambio_seguimiento.append("Estado del interés")
        if seguimiento.notas != actual.notas:
            cambio_seguimiento.append("Notas")
        if not actual.inscripcion_id and perfil_id is not None and perfil_id != actual.perfil_interes_id:
            cambio_seguimiento.append("Perfil")
        if cambio_seguimiento:
            cambios += cambio_seguimiento
            if actual.interes_id is None:
                op.interes_nuevo = (seguimiento, perfil_del_interes)
            else:
                op.interes = (actual.interes_id, actual.revision_interes, seguimiento, perfil_del_interes)
                if _entero(celdas, "rev_interes") != actual.revision_interes:
                    conflictos.append("su seguimiento")

        if inscrita is not None:
            cambio_inscripcion = self._cambio_inscripcion(op, actual, inscrita, perfil_id, perfiles)
            if cambio_inscripcion:
                cambios.append(cambio_inscripcion)
                if (_texto(celdas, "inscripcion") or ":") != huella_inscripcion(actual):
                    conflictos.append("su inscripción")

        if conflictos:
            raise ErrorDeFila("conflicto", f"Alguien cambió {' y '.join(conflictos)} después de tu descarga: "
                                           "se conserva lo más reciente. Descarga la planilla de nuevo.")
        if cambios:
            r.estado, r.detalle, r.operacion = "cambiara", cambios, op

    @staticmethod
    def _inscrita(hoja: HojaLeida, celdas: dict) -> bool | None:
        texto = _texto(celdas, "inscrita")
        if hoja.convocatoria_id is None:
            if texto is not None and _validar(lambda: leer_si_no(texto, "Inscripción confirmada")):
                raise ErrorDeFila("error", "El interés en una versión futura no tiene inscripción.")
            return None
        return _validar(lambda: leer_si_no(texto, "Inscripción confirmada"))

    @staticmethod
    def _cambio_inscripcion(op: Operacion, actual: FilaSeguimiento, inscrita: bool, perfil_id: int | None,
                            perfiles: list[Perfil]) -> str | None:
        if inscrita and actual.inscripcion_id is None:
            op.confirmar = _validar(lambda: perfil_activo(perfiles, perfil_id or actual.perfil_interes_id))
            return "Inscripción: se confirma"
        if not inscrita and actual.inscripcion_id is not None:
            op.retirar = actual.inscripcion_id
            return "Inscripción: se retira"
        if inscrita and perfil_id is not None and perfil_id != actual.perfil_inscripcion_id:
            op.cambiar_perfil = (actual.inscripcion_id, _validar(lambda: perfil_activo(perfiles, perfil_id)))
            return "Perfil de la inscripción"
        return None

    def _fila_nueva(self, r: ResultadoFila, hoja: HojaLeida, celdas: dict, perfiles: list[Perfil],
                    registradas: dict, actuales: dict) -> None:
        claves = ("nombres", "telefono", "apellidos", "correo", "pais", "departamento", "lugar_titulacion",
                  "perfil", "estado", "notas", "inscrita")
        if all(_texto(celdas, c) is None for c in claves):
            r.estado = "vacia"
            return
        if hoja.convocatoria_id is None:
            raise ErrorDeFila("error", "Las personas nuevas se agregan en la hoja de una convocatoria, "
                                       "no en la de interés futuro.")
        datos = _validar(lambda: DatosPersona(
            _texto(celdas, "nombres"), _texto(celdas, "telefono"), _texto(celdas, "apellidos"),
            _texto(celdas, "correo"), _texto(celdas, "pais"), _texto(celdas, "departamento"),
            _texto(celdas, "lugar_titulacion")).validados())
        r.persona = _nombre(datos)
        seguimiento = _validar(lambda: DatosSeguimiento(leer_estado(_texto(celdas, "estado")),
                                                        _texto(celdas, "notas")).validados())
        perfil_id = _perfil(perfiles, _texto(celdas, "perfil"))
        inscrita = self._inscrita(hoja, celdas)

        existente = registradas.get(datos.telefono)
        if existente is not None:
            r.persona = _nombre(existente.datos)
            if not _misma_persona(existente.datos, datos):
                raise ErrorDeFila("conflicto", "Ese celular ya es de una persona registrada con otros datos. "
                                               "Revisa su ficha en el panel.")
            ya = actuales.get((existente.id, hoja.convocatoria_id, None))
            if ya is not None:
                # Subir otra vez la planilla con la que se agregó: no se duplica nada.
                igual = (ya.estado_interes == seguimiento.estado and ya.notas == seguimiento.notas
                         and (ya.inscripcion_id is not None) == bool(inscrita))
                if igual:
                    return
                raise ErrorDeFila("conflicto", "La persona ya está registrada en esta convocatoria. Descarga "
                                               "la planilla de nuevo para editar su fila.")
            r.operacion = Operacion(interesado_id=existente.id, interes_nuevo=(seguimiento, perfil_id),
                                    confirmar=(_validar(lambda: perfil_activo(perfiles, perfil_id))
                                               if inscrita else None))
            r.estado, r.detalle = "nueva", ["Se agrega su interés en esta convocatoria (la persona ya estaba registrada)"]
            return
        r.operacion = Operacion(persona_nueva=datos, interes_nuevo=(seguimiento, perfil_id),
                                confirmar=_validar(lambda: perfil_activo(perfiles, perfil_id)) if inscrita else None)
        r.estado, r.detalle = "nueva", ["Persona nueva" + (", con la inscripción confirmada" if inscrita else "")]

    # --- Aplicación ----------------------------------------------------------------------------

    @staticmethod
    def _aplicar(unidad: UnidadDeTrabajoInteresados, actor: Usuario, fila: ResultadoFila, ahora: datetime) -> None:
        op = fila.operacion
        repo = unidad.interesados
        interesado_id = op.interesado_id
        if op.persona_nueva is not None:
            interesado_id = repo.crear_persona(op.persona_nueva, "planilla")
            repo.consentir_seguimiento(interesado_id, "planilla")
        if op.persona is not None:
            revision, datos = op.persona
            if not repo.actualizar_persona(interesado_id, revision, datos):
                raise ReglaIncumplida("Alguien cambió una persona mientras se aplicaba la planilla. "
                                      "No se guardó nada: súbela de nuevo.")
        if op.interes_nuevo is not None:
            seguimiento, perfil_id = op.interes_nuevo
            repo.crear_interes(interesado_id, fila.convocatoria_id, seguimiento, perfil_id)
        if op.interes is not None:
            interes_id, revision, seguimiento, perfil_id = op.interes
            if not repo.actualizar_interes(interes_id, revision, seguimiento, perfil_id):
                raise ReglaIncumplida("Alguien cambió un seguimiento mientras se aplicaba la planilla. "
                                      "No se guardó nada: súbela de nuevo.")
        if op.confirmar is not None:
            repo.confirmar_inscripcion(interesado_id, fila.convocatoria_id, op.confirmar, actor.id, ahora)
        if op.cambiar_perfil is not None:
            repo.cambiar_perfil_inscripcion(*op.cambiar_perfil)
        if op.retirar is not None:
            repo.retirar_inscripcion(op.retirar, ahora)


def _nombre(datos: DatosPersona) -> str:
    return " ".join(x for x in (datos.nombres, datos.apellidos) if x)


def _mostrar(celdas: dict) -> str:
    partes = [celdas.get("nombres"), celdas.get("apellidos")]
    return " ".join(p.strip() for p in partes if isinstance(p, str) and p.strip()) or "(sin nombre)"


def _misma_persona(guardada: DatosPersona, escrita: DatosPersona) -> bool:
    """Una fila nueva con el celular de alguien registrado: es la misma persona si lo que
    se escribió coincide con lo guardado (lo vacío no contradice nada)."""
    if not mismo_texto(guardada.nombres, escrita.nombres):
        return False
    for campo in CAMPOS_PERSONA:
        escrito = getattr(escrita, campo)
        if escrito is not None and not mismo_texto(escrito, getattr(guardada, campo)):
            return False
    return True


def _marcar_repetidas(resultados: list[ResultadoFila]) -> None:
    """La misma persona no puede cambiarse dos veces en un archivo: en la segunda fila la
    revisión ya no coincidiría. Un celular nuevo repetido tampoco."""
    por_persona: dict[object, list[ResultadoFila]] = defaultdict(list)
    for r in resultados:
        op = r.operacion
        if op is None:
            continue
        if op.persona is not None:
            por_persona[("id", op.interesado_id)].append(r)
        if op.persona_nueva is not None:
            por_persona[("celular", op.persona_nueva.telefono)].append(r)
        elif op.interes_nuevo is not None and op.interesado_id is not None:
            por_persona[("interes", op.interesado_id, r.convocatoria_id)].append(r)
    for (tipo, *_), filas in por_persona.items():
        if len(filas) > 1:
            numeros = ", ".join(f"{f.hoja} fila {f.fila}" for f in filas)
            for f in filas:
                f.estado, f.operacion = "error", None
                f.detalle = [f"La misma persona aparece con cambios en varias filas ({numeros}): "
                             "deja los cambios en una sola."]
