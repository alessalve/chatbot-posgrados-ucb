"""Etapa 6: lo que el chat entrega de los archivos y enlaces que se cargan en el panel.

- «material»: el brochure, el afiche y los documentos informativos vigentes de la
  convocatoria van adjuntos cuando se los piden (y la información general lo ofrece).
- «medios_pago»: el QR de pago habilitado va como imagen adjunta, junto a las cuentas.
- «requisitos»: un requisito con plantilla dice que la envía y la adjunta.
"""

from dataclasses import replace

import pytest

from app.aplicacion.chat.interpretacion import tema_por_regla
from app.aplicacion.consultas.contacto import fuera_de_alcance
from app.aplicacion.consultas.ficha import (
    describir_general,
    describir_materiales,
    describir_medios_pago,
    temas_disponibles,
)
from app.aplicacion.consultas.inscripcion import resolver_requisitos
from app.aplicacion.modelos import Adjunto, Material
from app.dominio.inscripcion import RequisitoDocumento
from tests.test_conversacion import CIBER, ficha
from tests.test_inscripcion import V5, CatalogoFalso

BROCHURE = Adjunto("Brochure Ciberseguridad V5", "brochure.pdf", "application/pdf", 900_000, "/archivos/10")
AFICHE = Adjunto("Afiche V5", "afiche.png", "image/png", 300_000, "/archivos/11")
MALLA = Adjunto("Malla curricular", "malla.pdf", "application/pdf", 200_000, "/archivos/12")
QR = Adjunto("QR Banco Ejemplo", "qr.png", "image/png", 40_000, "/archivos/13")
PLANTILLA = Adjunto("Carta de compromiso", "carta.pdf", "application/pdf", 50_000, "/archivos/14")

MATERIALES = [Material("brochure", BROCHURE), Material("afiche", AFICHE), Material("documento_informativo", MALLA)]


# --- Material informativo ----------------------------------------------------------


@pytest.mark.parametrize("mensaje", [
    "me pasas el brochure",
    "tienen algún folleto del diplomado?",
    "quiero el afiche",
    "envíame el pdf",
    "hay algun documento informativo?",
])
def test_pedir_el_brochure_se_reconoce_como_material(mensaje):
    assert tema_por_regla(mensaje) == "material"


def test_el_material_vigente_va_adjunto_y_se_nombra():
    parte = describir_materiales(replace(ficha(CIBER), materiales=MATERIALES))
    assert parte.estado == "respondida"
    assert parte.texto.startswith("Te envío el brochure, el afiche y el documento «Malla curricular» del programa")
    assert parte.adjuntos == (BROCHURE, AFICHE, MALLA)


def test_solo_el_brochure():
    parte = describir_materiales(replace(ficha(CIBER), materiales=MATERIALES[:1]))
    assert parte.texto.startswith("Te envío el brochure del programa")
    assert parte.adjuntos == (BROCHURE,)


def test_sin_material_se_deriva_al_contacto_sin_avisos():
    f = ficha(CIBER)
    parte = describir_materiales(f)
    assert parte.adjuntos == ()
    assert parte.texto == fuera_de_alcance(f.contacto)


def test_la_informacion_general_ofrece_el_brochure_solo_si_existe():
    oferta = "Si quieres el brochure del programa, pídemelo y te lo envío."
    assert oferta in describir_general(replace(ficha(CIBER), materiales=MATERIALES)).texto
    assert oferta not in describir_general(ficha(CIBER)).texto
    # Un afiche solo no se ofrece como brochure.
    assert oferta not in describir_general(replace(ficha(CIBER), materiales=MATERIALES[1:2])).texto


# --- QR de pago ---------------------------------------------------------------------


def test_el_qr_habilitado_va_como_imagen_junto_a_las_cuentas():
    parte = describir_medios_pago(replace(ficha(CIBER), qrs=[QR]))
    assert parte.texto.startswith("Puedes pagar de estas formas:\n• Depósito o transferencia")
    assert "• Código QR «QR Banco Ejemplo»: te envío la imagen" in parte.texto
    assert parte.adjuntos == (QR,)


def test_solo_con_qr_tambien_hay_formas_de_pago():
    f = replace(ficha(CIBER), cuentas=[], qrs=[QR])
    assert describir_medios_pago(f).adjuntos == (QR,)
    assert "las formas de pago" in temas_disponibles(f)


def test_sin_qr_no_se_adjunta_nada():
    assert describir_medios_pago(ficha(CIBER)).adjuntos == ()


# --- Plantillas de requisitos -----------------------------------------------------


def test_un_requisito_con_plantilla_la_menciona_y_la_adjunta():
    datos = replace(
        V5,
        requisitos=[RequisitoDocumento("Carta de compromiso", None, False, plantilla="Carta de compromiso")],
        plantillas=(PLANTILLA,),
    )
    parte = resolver_requisitos(CatalogoFalso(datos), 1)
    assert "• Carta de compromiso. Te envío la plantilla «Carta de compromiso»" in parte.texto
    assert parte.adjuntos == (PLANTILLA,)


def test_sin_plantillas_no_hay_adjuntos():
    assert resolver_requisitos(CatalogoFalso(V5), 1).adjuntos == ()
