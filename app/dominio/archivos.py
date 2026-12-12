"""Reglas de los archivos que se suben desde el panel y de los enlaces que publica el chat.

Archivos (sección 4 del plan del panel):
- el tipo se reconoce por el **contenido** (la firma de los primeros bytes), nunca por la
  extensión: un texto renombrado «brochure.pdf» se rechaza;
- cada tipo de archivo admite solo ciertos formatos (la guía, solo PDF; el QR, solo imagen);
- hay un tamaño máximo;
- se calcula la huella SHA-256, que identifica el contenido y permite verificarlo;
- el nombre en disco lo genera el sistema; el nombre original solo se usa como nombre
  de descarga, limpio y con la extensión del tipo real.

Enlaces: siempre https; el del grupo de WhatsApp, con la forma de una invitación.

Python puro: se prueba sin base de datos (tests/test_archivos_dominio.py). La base repite
lo esencial como última barrera (migraciones 24 y 29).
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from app.dominio.convocatorias import LONGITUD_MAXIMA_TEXTO_CORTO, _texto
from app.dominio.errores import ReglaIncumplida

TipoArchivo = Literal["brochure", "afiche", "documento_informativo", "guia_titulacion", "plantilla", "qr_pago"]
TipoEnlace = Literal["formulario_inscripcion", "normas_posgrado", "grupo_estudiantes"]

PDF, PNG, JPEG = "application/pdf", "image/png", "image/jpeg"

# Firma de cada formato admitido (los mismos que el CHECK archivos_tipo_mime_check).
FIRMAS: dict[str, bytes] = {
    PDF: b"%PDF-",
    PNG: b"\x89PNG\r\n\x1a\n",
    JPEG: b"\xff\xd8\xff",
}
EXTENSIONES = {PDF: "pdf", PNG: "png", JPEG: "jpg"}
NOMBRES_FORMATO = {PDF: "PDF", PNG: "PNG", JPEG: "JPEG"}


@dataclass(frozen=True)
class ReglaTipo:
    nombre: str  # como lo lee la persona en el panel
    formatos: tuple[str, ...]
    de_convocatoria: bool  # False: institucional (vale para todos los programas)
    unico: bool  # solo uno vigente a la vez: subir otro reemplaza al anterior


TIPOS: dict[TipoArchivo, ReglaTipo] = {
    "brochure": ReglaTipo("Brochure", (PDF, PNG, JPEG), True, True),
    "afiche": ReglaTipo("Afiche", (PNG, JPEG, PDF), True, True),
    "documento_informativo": ReglaTipo("Documento informativo", (PDF, PNG, JPEG), True, False),
    "guia_titulacion": ReglaTipo("Guía de titulación", (PDF,), False, True),
    "plantilla": ReglaTipo("Plantilla", (PDF,), False, False),
    "qr_pago": ReglaTipo("QR de pago", (PNG, JPEG), False, False),
}
TIPOS_DE_CONVOCATORIA = tuple(t for t, r in TIPOS.items() if r.de_convocatoria)
# El QR se sube desde «Medios de pago»: es el archivo de un medio de pago.
TIPOS_INSTITUCIONALES = ("guia_titulacion", "plantilla")

TAMANO_MAXIMO_POR_DEFECTO = 10 * 1024 * 1024  # 10 MB, configurable (ARCHIVOS_TAMANO_MAXIMO_MB)
LONGITUD_MAXIMA_NOMBRE = 120


def detectar_formato(contenido: bytes) -> str | None:
    """El formato real según los primeros bytes, o None si no es uno de los admitidos."""
    return next((formato for formato, firma in FIRMAS.items() if contenido.startswith(firma)), None)


def mostrar_tamano(bytes_: int) -> str:
    """10485760 → «10 MB»; 3196768 → «3,0 MB»; 2048 → «2 KB»."""
    if bytes_ >= 1024 * 1024:
        megas = bytes_ / (1024 * 1024)
        return f"{megas:.0f} MB" if megas == int(megas) else f"{megas:.1f} MB".replace(".", ",")
    return f"{max(1, round(bytes_ / 1024))} KB"


def nombre_de_descarga(original: str | None, formato: str) -> str:
    """El nombre con el que se descarga: sin carpetas ni caracteres de control, con la
    extensión del formato real. «C:\\fotos\\Brochure V5.PDF» → «Brochure V5.pdf».

    Nunca se usa para ubicar el archivo en el disco: allí el nombre lo genera el sistema."""
    base = re.split(r"[\\/]", original or "")[-1]
    base = "".join(c for c in unicodedata.normalize("NFC", base)
                   if unicodedata.category(c)[0] != "C" and c not in '"<>|*?:')
    base = " ".join(base.split()).strip(" .")
    raiz = base.rsplit(".", 1)[0].strip(" .") if "." in base else base
    raiz = raiz[:LONGITUD_MAXIMA_NOMBRE] or "archivo"
    return f"{raiz}.{EXTENSIONES[formato]}"


@dataclass(frozen=True)
class ArchivoValidado:
    """Un archivo subido que cumple las reglas, listo para guardarse."""

    tipo: TipoArchivo
    titulo: str
    nombre_archivo: str
    tipo_mime: str
    contenido: bytes
    hash_sha256: str

    @property
    def tamano_bytes(self) -> int:
        return len(self.contenido)

    @property
    def extension(self) -> str:
        return EXTENSIONES[self.tipo_mime]


def validar_archivo(tipo: str, titulo: str | None, nombre_original: str | None, contenido: bytes,
                    tamano_maximo: int = TAMANO_MAXIMO_POR_DEFECTO) -> ArchivoValidado:
    """Comprueba el archivo en este orden: el tipo existe, el título, que no esté vacío ni
    pase del tamaño máximo, y que su contenido sea de un formato admitido para ese tipo."""
    regla = TIPOS.get(tipo)  # type: ignore[call-overload]
    if regla is None:
        raise ReglaIncumplida("Elige el tipo de archivo de la lista.")
    titulo_limpio = _texto(titulo, "Título", LONGITUD_MAXIMA_TEXTO_CORTO)
    if titulo_limpio is None:
        raise ReglaIncumplida("Escribe el título del archivo: el chat lo nombra así al enviarlo.")
    if not contenido:
        raise ReglaIncumplida("Elige un archivo: el que llegó está vacío.")
    if len(contenido) > tamano_maximo:
        raise ReglaIncumplida(f"El archivo pesa más de {mostrar_tamano(tamano_maximo)}, el máximo permitido.")
    formato = detectar_formato(contenido)
    nombres = [NOMBRES_FORMATO[f] for f in regla.formatos]
    admitidos = nombres[0] if len(nombres) == 1 else f"{', '.join(nombres[:-1])} o {nombres[-1]}"
    if formato is None:
        raise ReglaIncumplida(f"El contenido del archivo no es {admitidos}, aunque su nombre lo diga. "
                              "Súbelo de nuevo desde el documento original.")
    if formato not in regla.formatos:
        raise ReglaIncumplida(f"{regla.nombre}: solo se admite {admitidos}; el archivo es {NOMBRES_FORMATO[formato]}.")
    return ArchivoValidado(tipo, titulo_limpio, nombre_de_descarga(nombre_original, formato), formato,  # type: ignore[arg-type]
                           contenido, hashlib.sha256(contenido).hexdigest())


# --- Enlaces --------------------------------------------------------------------------------

NOMBRES_ENLACE: dict[TipoEnlace, str] = {
    "formulario_inscripcion": "Formulario de inscripción",
    "normas_posgrado": "Normas Específicas de Postgrado",
    "grupo_estudiantes": "Grupo de WhatsApp de estudiantes",
}
# Los enlaces institucionales valen para todos los programas (migración 13).
ENLACES_INSTITUCIONALES: tuple[TipoEnlace, ...] = ("formulario_inscripcion", "normas_posgrado")
LONGITUD_MAXIMA_URL = 500

# Una invitación a un grupo: https://chat.whatsapp.com/<código>. WhatsApp a veces agrega
# parámetros al compartirla (?mode=…); no son parte de la invitación y se quitan.
GRUPO_WHATSAPP = re.compile(r"https://chat\.whatsapp\.com/(?:invite/)?([A-Za-z0-9]{10,64})/?(?:\?[\w=&.-]*)?")
URL_SEGURA = re.compile(r"https://[^\s/?#]+\.[^\s/?#]+(?:[/?#]\S*)?")


def validar_enlace(tipo: str, url: str | None) -> str:
    """La dirección limpia, lista para guardar; si no cumple, un mensaje claro."""
    if tipo not in NOMBRES_ENLACE:
        raise ReglaIncumplida("Ese tipo de enlace no existe.")
    limpia = (url or "").strip()
    if not limpia:
        raise ReglaIncumplida("Escribe la dirección del enlace.")
    if len(limpia) > LONGITUD_MAXIMA_URL:
        raise ReglaIncumplida(f"La dirección admite hasta {LONGITUD_MAXIMA_URL} caracteres.")
    if tipo == "grupo_estudiantes":
        invitacion = GRUPO_WHATSAPP.fullmatch(limpia)
        if invitacion is None:
            raise ReglaIncumplida("El enlace del grupo debe ser una invitación de WhatsApp, con la forma "
                                  "https://chat.whatsapp.com/… (en WhatsApp: Info del grupo → Invitar mediante enlace).")
        return f"https://chat.whatsapp.com/{invitacion.group(1)}"
    if not URL_SEGURA.fullmatch(limpia):
        raise ReglaIncumplida("La dirección debe empezar con https:// y no llevar espacios.")
    return limpia
