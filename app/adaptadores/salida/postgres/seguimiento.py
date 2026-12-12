"""Personas interesadas en el panel (etapa 7): implementa RepositorioInteresados.

Lee de la vista reporte_seguimiento (migraciones 26 y 30) y escribe en interesados,
intereses, inscripciones y consentimientos_contacto. SQL explícito con parámetros,
dentro de la transacción de la unidad de trabajo.

La revisión y actualizado_en los incrementa la base (disparadores de la migración 25):
aquí solo se compara la revisión en el WHERE, para no pisar un cambio más reciente.
Las reglas de la base siguen como última barrera: celular único, forma del correo,
estado del interés y una sola inscripción vigente por persona y convocatoria.
"""

from typing import Self

import psycopg

from app.adaptadores.salida.postgres.convocatorias import ConvocatoriasPostgres, ProgramasPostgres
from app.adaptadores.salida.postgres.unidad_de_trabajo import UnidadDeTrabajoPostgres
from app.aplicacion.panel.puertos import FilaSeguimiento, FiltroSeguimiento, Perfil, PersonaGuardada
from app.dominio.interesados import DatosPersona, DatosSeguimiento

COLUMNAS_PERSONA = ("nombres", "telefono", "apellidos", "correo", "pais", "departamento_residencia",
                    "lugar_titulacion")
COLUMNAS_VISTA = (
    "interesado_id, revision_interesado, nombres, telefono, apellidos, correo, pais, departamento_residencia, "
    "lugar_titulacion, programa_id, programa, numero_version, interes_en, perfil, estado_interes, "
    "estado_inscripcion, interes_registrado_en, confirmado_en, convocatoria_id, programa_futuro_id, "
    "interes_id, revision_interes, notas, perfil_interes_id, inscripcion_id, perfil_inscripcion_id"
)
ORDEN = "programa, numero_version DESC NULLS LAST, interes_registrado_en DESC NULLS LAST, nombres"
FILTROS = {
    "programa_id": "programa_id = %s",
    "convocatoria_id": "convocatoria_id = %s",
    "interes_en": "interes_en = %s",
    "estado_interes": "estado_interes = %s",
    "estado_inscripcion": "estado_inscripcion = %s",
}


def _fila(r: tuple) -> FilaSeguimiento:
    return FilaSeguimiento(r[0], r[1], DatosPersona(*r[2:9]), *r[9:])


class InteresadosPanelPostgres:
    def __init__(self, conexion: psycopg.Connection):
        self.conexion = conexion

    def listar(self, programas: frozenset[int], filtro: FiltroSeguimiento) -> list[FilaSeguimiento]:
        condiciones, parametros = ["programa_id = ANY(%s)"], [list(programas)]
        for campo, condicion in FILTROS.items():
            valor = getattr(filtro, campo)
            if valor is not None:
                condiciones.append(condicion)
                parametros.append(valor)
        return [_fila(r) for r in self.conexion.execute(
            f"SELECT {COLUMNAS_VISTA} FROM reporte_seguimiento WHERE {' AND '.join(condiciones)} ORDER BY {ORDEN}",
            parametros).fetchall()]

    def filas_de(self, interesado_ids: list[int]) -> list[FilaSeguimiento]:
        if not interesado_ids:
            return []
        return [_fila(r) for r in self.conexion.execute(
            f"SELECT {COLUMNAS_VISTA} FROM reporte_seguimiento WHERE interesado_id = ANY(%s) ORDER BY {ORDEN}",
            (interesado_ids,)).fetchall()]

    def persona(self, interesado_id: int) -> PersonaGuardada | None:
        fila = self.conexion.execute(
            f"SELECT id, {', '.join(COLUMNAS_PERSONA)}, revision, canal_origen, creado_en "
            "FROM interesados WHERE id = %s", (interesado_id,)).fetchone()
        return _persona(fila) if fila else None

    def por_telefono(self, telefonos: list[str]) -> dict[str, PersonaGuardada]:
        filas = self.conexion.execute(
            f"SELECT id, {', '.join(COLUMNAS_PERSONA)}, revision, canal_origen, creado_en "
            "FROM interesados WHERE telefono = ANY(%s)", (telefonos,)).fetchall()
        return {f[2]: _persona(f) for f in filas}

    def crear_persona(self, datos: DatosPersona, canal: str) -> int:
        return self.conexion.execute(
            f"INSERT INTO interesados ({', '.join(COLUMNAS_PERSONA)}, canal_origen) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id", (*_valores(datos), canal)).fetchone()[0]

    def actualizar_persona(self, interesado_id: int, revision: int, datos: DatosPersona) -> bool:
        asignaciones = ", ".join(f"{c} = %s" for c in COLUMNAS_PERSONA)
        cursor = self.conexion.execute(
            f"UPDATE interesados SET {asignaciones} WHERE id = %s AND revision = %s",
            (*_valores(datos), interesado_id, revision))
        return cursor.rowcount == 1

    def crear_interes(self, interesado_id: int, convocatoria_id: int, seguimiento: DatosSeguimiento,
                      perfil_id: int | None) -> int:
        return self.conexion.execute(
            "INSERT INTO intereses (interesado_id, convocatoria_id, estado, notas, perfil_id) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (interesado_id, convocatoria_id, seguimiento.estado, seguimiento.notas, perfil_id)).fetchone()[0]

    def actualizar_interes(self, interes_id: int, revision: int, seguimiento: DatosSeguimiento,
                           perfil_id: int | None) -> bool:
        cursor = self.conexion.execute(
            "UPDATE intereses SET estado = %s, notas = %s, perfil_id = %s WHERE id = %s AND revision = %s",
            (seguimiento.estado, seguimiento.notas, perfil_id, interes_id, revision))
        return cursor.rowcount == 1

    def confirmar_inscripcion(self, interesado_id: int, convocatoria_id: int, perfil_id: int,
                              confirmado_por: int, momento) -> int:
        return self.conexion.execute(
            "INSERT INTO inscripciones (interesado_id, convocatoria_id, perfil_id, confirmado_por, confirmado_en) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (interesado_id, convocatoria_id, perfil_id, confirmado_por, momento)).fetchone()[0]

    def cambiar_perfil_inscripcion(self, inscripcion_id: int, perfil_id: int) -> None:
        self.conexion.execute("UPDATE inscripciones SET perfil_id = %s WHERE id = %s AND retirada_en IS NULL",
                              (perfil_id, inscripcion_id))

    def retirar_inscripcion(self, inscripcion_id: int, momento) -> None:
        # GREATEST: una inscripción registrada con fecha de hoy y retirada enseguida no
        # puede quedar retirada «antes» de confirmarse (CHECK inscripciones_retiro_posterior).
        self.conexion.execute(
            "UPDATE inscripciones SET retirada_en = GREATEST(%s, confirmado_en) WHERE id = %s AND retirada_en IS NULL",
            (momento, inscripcion_id))

    def consentir_seguimiento(self, interesado_id: int, origen: str) -> None:
        """Quien dio sus datos a la coordinación para que le hagan seguimiento lo aceptó.
        Si lo había retirado y vuelve a pedirlo, se renueva."""
        self.conexion.execute(
            """
            INSERT INTO consentimientos_contacto (interesado_id, finalidad, origen)
            VALUES (%s, 'seguimiento', %s)
            ON CONFLICT (interesado_id, finalidad) DO UPDATE
            SET origen = EXCLUDED.origen, otorgado_en = now(), retirado_en = NULL
            WHERE consentimientos_contacto.retirado_en IS NOT NULL
            """, (interesado_id, origen))

    def perfiles(self) -> list[Perfil]:
        return [Perfil(*f) for f in self.conexion.execute(
            "SELECT id, nombre, activo FROM perfiles_postulante ORDER BY orden").fetchall()]


def _persona(fila: tuple) -> PersonaGuardada:
    return PersonaGuardada(fila[0], DatosPersona(*fila[1:8]), fila[8], fila[9], fila[10])


def _valores(datos: DatosPersona) -> tuple:
    return tuple(getattr(datos, c) for c in COLUMNAS_PERSONA)


class UnidadDeTrabajoInteresadosPostgres(UnidadDeTrabajoPostgres):
    convocatorias: ConvocatoriasPostgres
    programas: ProgramasPostgres
    interesados: InteresadosPanelPostgres

    def __enter__(self) -> Self:
        super().__enter__()
        self.convocatorias = ConvocatoriasPostgres(self.conexion)
        self.programas = ProgramasPostgres(self.conexion)
        self.interesados = InteresadosPanelPostgres(self.conexion)
        return self
