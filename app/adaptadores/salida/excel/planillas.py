"""Planilla de seguimiento en Excel con openpyxl: implementa Planillas.

Escribir:
- una hoja «Instrucciones», una hoja por convocatoria y una hoja oculta «_hojas» que
  dice a qué convocatoria (o programa futuro) corresponde cada hoja;
- hojas protegidas sin contraseña (evitan errores, no son seguridad: la seguridad es
  la revisión y el alcance al subir): solo se desbloquean las columnas de color;
- columnas de id y revisión ocultas;
- todo valor va como texto. Uno que empieza con =, +, - o @ se marca como texto
  literal (quotePrefix): Excel no lo interpreta como fórmula (inyección de fórmulas).

Leer:
- en modo de solo lectura y sin evaluar fórmulas: una celda con fórmula se devuelve
  como Formula y el caso de uso rechaza la fila;
- las columnas se reconocen por su título, no por su posición;
- con un límite de filas.
"""

import zipfile
from datetime import date, datetime
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill, Protection
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.worksheet.datavalidation import DataValidation

from app.aplicacion.panel.puertos import Celda, ColumnaPlanilla, Formula, HojaLeida, HojaPlanilla
from app.dominio.errores import ReglaIncumplida

HOJA_INSTRUCCIONES = "Instrucciones"
HOJA_META = "_hojas"
FILAS_EN_BLANCO = 200  # para agregar personas nuevas al final
COLOR_EDITABLE = PatternFill("solid", fgColor="FFF4C2")
COLOR_ENCABEZADO = PatternFill("solid", fgColor="1F3864")
INICIO_PELIGROSO = ("=", "+", "-", "@")
NO_ES_PLANILLA = "El archivo no es una planilla de Excel (.xlsx). Sube la planilla descargada del panel."


def _escribir(celda, valor: str | None) -> None:
    if valor is None:
        return
    celda.value = valor
    celda.data_type = "s"  # nunca fórmula
    if valor.startswith(INICIO_PELIGROSO):
        celda.quotePrefix = True


class PlanillasExcel:
    def escribir(self, columnas: list[ColumnaPlanilla], hojas: list[HojaPlanilla],
                 instrucciones: list[str]) -> bytes:
        libro = Workbook()
        guia = libro.active
        guia.title = HOJA_INSTRUCCIONES
        guia.column_dimensions["A"].width = 110
        for i, linea in enumerate(instrucciones, start=1):
            _escribir(guia.cell(i, 1), linea)
            guia.cell(i, 1).alignment = Alignment(wrap_text=True)
        guia.cell(1, 1).font = Font(bold=True, size=13)
        fila = len(instrucciones) + 2
        _escribir(guia.cell(fila, 1), "Hojas de esta planilla:")
        guia.cell(fila, 1).font = Font(bold=True)
        for hoja in hojas:
            fila += 1
            _escribir(guia.cell(fila, 1), f"• {hoja.nombre}: {hoja.titulo}")

        meta = libro.create_sheet(HOJA_META)
        meta.append(["hoja", "convocatoria_id", "programa_futuro_id"])
        for hoja in hojas:
            meta.append([hoja.nombre, hoja.convocatoria_id, hoja.programa_futuro_id])
        meta.sheet_state = "veryHidden"
        meta.protection.sheet = True

        for hoja in hojas:
            self._hoja(libro.create_sheet(hoja.nombre), columnas, hoja)
        salida = BytesIO()
        libro.save(salida)
        return salida.getvalue()

    @staticmethod
    def _hoja(hoja, columnas: list[ColumnaPlanilla], datos: HojaPlanilla) -> None:
        for j, columna in enumerate(columnas, start=1):
            celda = hoja.cell(1, j)
            _escribir(celda, columna.titulo)
            celda.font = Font(bold=True, color="FFFFFF")
            celda.fill = COLOR_EDITABLE if columna.editable else COLOR_ENCABEZADO
            if columna.editable:
                celda.font = Font(bold=True)
            letra = get_column_letter(j)
            hoja.column_dimensions[letra].width = columna.ancho
            hoja.column_dimensions[letra].hidden = columna.oculta
        ultima = len(datos.filas) + 1
        for i, fila in enumerate(datos.filas, start=2):
            for j, columna in enumerate(columnas, start=1):
                celda = hoja.cell(i, j)
                _escribir(celda, fila.get(columna.clave))
                if columna.editable:
                    celda.fill = COLOR_EDITABLE
                    celda.protection = Protection(locked=False)
        for i in range(ultima + 1, ultima + 1 + FILAS_EN_BLANCO):
            for j, columna in enumerate(columnas, start=1):
                if columna.editable or columna.solo_filas_nuevas:
                    hoja.cell(i, j).protection = Protection(locked=False)

        ultima_fila = ultima + FILAS_EN_BLANCO
        claves = [c.clave for c in columnas]
        for clave, opciones in (("estado", '"Nuevo,Contactado,Descartado"'), ("inscrita", '"sí,no"')):
            if clave in claves:
                letra = get_column_letter(claves.index(clave) + 1)
                validacion = DataValidation(type="list", formula1=opciones, allow_blank=True)
                validacion.add(f"{letra}2:{letra}{ultima_fila}")
                hoja.add_data_validation(validacion)

        hoja.freeze_panes = "A2"
        hoja.auto_filter.ref = f"A1:{get_column_letter(len(columnas))}{ultima}"
        protegida = hoja.protection
        protegida.sheet = True
        # Permitido aunque la hoja esté protegida: ordenar, filtrar y ajustar el ancho.
        protegida.sort = protegida.autoFilter = protegida.formatColumns = protegida.formatRows = False

    # --- Leer ----------------------------------------------------------------------------------

    def leer(self, contenido: bytes, columnas: list[ColumnaPlanilla], maximo_filas: int) -> list[HojaLeida]:
        try:
            libro = load_workbook(BytesIO(contenido), read_only=True, data_only=False)
        except (zipfile.BadZipFile, InvalidFileException, KeyError, OSError, ValueError):
            raise ReglaIncumplida(NO_ES_PLANILLA)
        try:
            if HOJA_META not in libro.sheetnames:
                raise ReglaIncumplida("La planilla no es la descargada del panel (le falta su hoja de control). "
                                      "Descárgala de nuevo desde «Interesados».")
            meta = {}
            for nombre, convocatoria, futuro in libro[HOJA_META].iter_rows(min_row=2, max_col=3, values_only=True):
                if nombre:
                    meta[str(nombre)] = (_id(convocatoria), _id(futuro))
            por_titulo = {c.titulo.casefold(): c.clave for c in columnas}
            hojas, total = [], 0
            for nombre in libro.sheetnames:
                if nombre in (HOJA_INSTRUCCIONES, HOJA_META):
                    continue
                convocatoria_id, futuro_id = meta.get(nombre, (None, None))
                filas = list(self._filas(libro[nombre], por_titulo))
                total += len(filas)
                if total > maximo_filas:
                    raise ReglaIncumplida(f"La planilla tiene más de {maximo_filas} filas. Divídela por convocatoria.")
                hojas.append(HojaLeida(nombre, convocatoria_id, futuro_id, filas))
            return hojas
        finally:
            libro.close()

    @staticmethod
    def _filas(hoja, por_titulo: dict[str, str]):
        encabezado: dict[int, str] = {}
        for numero, fila in enumerate(hoja.iter_rows(), start=1):
            if numero == 1:
                for j, celda in enumerate(fila):
                    titulo = celda.value
                    if isinstance(titulo, str) and titulo.strip().casefold() in por_titulo:
                        encabezado[j] = por_titulo[titulo.strip().casefold()]
                if "id_persona" not in encabezado.values():
                    raise ReglaIncumplida(f"La hoja «{hoja.title}» no tiene las columnas de la planilla del panel.")
                continue
            celdas: dict[str, Celda] = {}
            for j, celda in enumerate(fila):
                clave = encabezado.get(j)
                if clave is not None:
                    celdas[clave] = _valor(celda)
            if any(v is not None for v in celdas.values()):
                yield numero, celdas


def _valor(celda) -> Celda:
    valor = celda.value
    if valor is None:
        return None
    if celda.data_type == "f":
        return Formula(str(valor))
    if isinstance(valor, bool):
        return "sí" if valor else "no"
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))  # un celular escrito como número: 71234567.0
    if isinstance(valor, datetime | date):
        return valor.strftime("%d/%m/%Y")
    texto = str(valor).strip()
    return texto or None


def _id(valor) -> int | None:
    try:
        return int(valor) if valor not in (None, "") else None
    except (TypeError, ValueError):
        return None
