"""Reglas de los archivos subidos y de los enlaces (app/dominio/archivos.py), sin base ni red."""

import hashlib

import pytest

from app.dominio.archivos import (
    detectar_formato,
    mostrar_tamano,
    nombre_de_descarga,
    validar_archivo,
    validar_enlace,
)
from app.dominio.errores import ReglaIncumplida
from tests.dobles_panel import JPEG, PDF, PNG

# --- El tipo se reconoce por el contenido --------------------------------------------------------


@pytest.mark.parametrize(("contenido", "formato"), [
    (PDF, "application/pdf"), (PNG, "image/png"), (JPEG, "image/jpeg"),
    (b"<html><script>alert(1)</script></html>", None),
    (b"PK\x03\x04 un .docx o .zip", None),
    (b"  %PDF-1.7 con espacios delante", None),  # la firma va en el byte 0
    (b"", None),
])
def test_el_formato_sale_de_los_primeros_bytes(contenido, formato):
    assert detectar_formato(contenido) == formato


def test_un_pdf_falso_se_rechaza_aunque_se_llame_pdf():
    with pytest.raises(ReglaIncumplida, match="El contenido del archivo no es PDF, PNG o JPEG, aunque su nombre lo diga"):
        validar_archivo("brochure", "Brochure V5", "brochure.pdf", b"Esto es texto, no un PDF.")


def test_una_imagen_no_sirve_como_guia_y_un_pdf_no_sirve_como_qr():
    with pytest.raises(ReglaIncumplida, match="Guía de titulación: solo se admite PDF; el archivo es PNG"):
        validar_archivo("guia_titulacion", "Guía", "guia.pdf", PNG)
    with pytest.raises(ReglaIncumplida, match="QR de pago: solo se admite PNG o JPEG; el archivo es PDF"):
        validar_archivo("qr_pago", "QR", "qr.png", PDF)


def test_un_archivo_valido_lleva_su_huella_y_un_nombre_limpio():
    archivo = validar_archivo("brochure", "  Brochure V5  ", "C:\\Users\\coord\\Brochure V5.PDF", PDF)
    assert (archivo.titulo, archivo.nombre_archivo, archivo.tipo_mime) == ("Brochure V5", "Brochure V5.pdf",
                                                                         "application/pdf")
    assert archivo.hash_sha256 == hashlib.sha256(PDF).hexdigest() and archivo.tamano_bytes == len(PDF)
    assert archivo.extension == "pdf"


@pytest.mark.parametrize(("tipo", "titulo", "contenido", "mensaje"), [
    ("contrato", "X", PDF, "Elige el tipo de archivo de la lista"),
    ("brochure", "   ", PDF, "Escribe el título del archivo"),
    ("brochure", "Brochure", b"", "Elige un archivo: el que llegó está vacío"),
])
def test_tipo_titulo_y_archivo_son_obligatorios(tipo, titulo, contenido, mensaje):
    with pytest.raises(ReglaIncumplida, match=mensaje):
        validar_archivo(tipo, titulo, "a.pdf", contenido)


def test_el_tamano_maximo_se_cumple_al_byte():
    validar_archivo("brochure", "B", "b.pdf", PDF + b"x" * (100 - len(PDF)), tamano_maximo=100)
    with pytest.raises(ReglaIncumplida, match="pesa más de 1 KB"):
        validar_archivo("brochure", "B", "b.pdf", PDF + b"x" * (1024 - len(PDF) + 1), tamano_maximo=1024)


@pytest.mark.parametrize(("original", "formato", "esperado"), [
    ("../../etc/passwd", "application/pdf", "passwd.pdf"),  # nunca una ruta
    ("foto.final.JPG", "image/jpeg", "foto.final.jpg"),
    ("qr", "image/png", "qr.png"),  # sin extensión: la del formato real
    ("documento.exe", "application/pdf", "documento.pdf"),  # la extensión es la del contenido
    ('nom"bre<raro>\x00.pdf', "application/pdf", "nombreraro.pdf"),
    ("", "application/pdf", "archivo.pdf"),
    (None, "image/png", "archivo.png"),
])
def test_el_nombre_de_descarga_no_trae_rutas_ni_caracteres_peligrosos(original, formato, esperado):
    assert nombre_de_descarga(original, formato) == esperado


def test_el_tamano_se_muestra_como_lo_lee_una_persona():
    assert (mostrar_tamano(10 * 1024 * 1024), mostrar_tamano(3196768), mostrar_tamano(2048)) == ("10 MB", "3,0 MB",
                                                                                                 "2 KB")


# --- Enlaces ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("escrito", "guardado"), [
    ("https://chat.whatsapp.com/AbCdEfGhIjKlMnOpQrStUv", "https://chat.whatsapp.com/AbCdEfGhIjKlMnOpQrStUv"),
    ("  https://chat.whatsapp.com/AbCdEfGhIjKlMnOpQrStUv?mode=ac_t ", "https://chat.whatsapp.com/AbCdEfGhIjKlMnOpQrStUv"),
    ("https://chat.whatsapp.com/invite/AbCdEfGhIjKlMnOpQrStUv/", "https://chat.whatsapp.com/AbCdEfGhIjKlMnOpQrStUv"),
])
def test_el_grupo_se_guarda_como_invitacion_limpia(escrito, guardado):
    assert validar_enlace("grupo_estudiantes", escrito) == guardado


@pytest.mark.parametrize("url", [
    "http://chat.whatsapp.com/AbCdEfGhIjKlMnOpQrStUv",  # sin https
    "https://chat.whatsapp.com.sitio-falso.com/AbCdEfGhIj",
    "https://wa.me/59170000099",  # es un chat con una persona, no un grupo
    "https://chat.whatsapp.com/",
    "https://chat.whatsapp.com/abc<script>",
])
def test_un_grupo_que_no_es_invitacion_de_whatsapp_se_rechaza(url):
    with pytest.raises(ReglaIncumplida, match="debe ser una invitación de WhatsApp"):
        validar_enlace("grupo_estudiantes", url)


def test_los_enlaces_institucionales_exigen_https_y_sin_espacios():
    assert validar_enlace("formulario_inscripcion", " https://posgrado-form.ejemplo.cloud/ ") == \
        "https://posgrado-form.ejemplo.cloud/"
    for url in ("http://posgrado.ejemplo.cloud", "https://con espacios.cloud", "javascript:alert(1)", "https://sinpunto"):
        with pytest.raises(ReglaIncumplida, match="https://"):
            validar_enlace("normas_posgrado", url)
    with pytest.raises(ReglaIncumplida, match="Escribe la dirección"):
        validar_enlace("normas_posgrado", "  ")
    with pytest.raises(ReglaIncumplida, match="hasta 500 caracteres"):
        validar_enlace("normas_posgrado", "https://a.bo/" + "x" * 500)
    with pytest.raises(ReglaIncumplida, match="no existe"):
        validar_enlace("grupo_docentes", "https://chat.whatsapp.com/AbCdEfGhIjKl")
