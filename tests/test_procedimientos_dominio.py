"""Reglas de pasos, requisitos, perfiles y contactos (dominio puro, sin base de datos)."""

import pytest

from app.dominio.errores import ReglaIncumplida
from app.dominio.procedimientos import (
    MARCADORES_INSCRIPCION,
    MARCADORES_TITULACION,
    DatosContacto,
    DatosPaso,
    DatosPerfil,
    DatosRequisito,
    codigo_de_perfil,
)

# --- Pasos y marcadores ----------------------------------------------------------------------------


def test_un_paso_valido_se_limpia():
    paso = DatosPaso(3, "  Completa el formulario de inscripción: {formulario}  ").validados(MARCADORES_INSCRIPCION)
    assert paso == DatosPaso(3, "Completa el formulario de inscripción: {formulario}")


@pytest.mark.parametrize("orden, mensaje", [(None, "Escribe el número de orden"), (0, "va de 1 a 999"),
                                            (1000, "va de 1 a 999")])
def test_el_orden_es_obligatorio_y_acotado(orden, mensaje):
    with pytest.raises(ReglaIncumplida, match=mensaje):
        DatosPaso(orden, "Algo").validados(MARCADORES_INSCRIPCION)


def test_la_instruccion_es_obligatoria():
    with pytest.raises(ReglaIncumplida, match="Escribe la instrucción"):
        DatosPaso(1, "   ").validados(MARCADORES_INSCRIPCION)


@pytest.mark.parametrize("texto, fragmento", [
    ("Agenda una cita: {agenda}.", "{agenda}"),            # dato que el chat no conoce
    ("Habla con {director}.", "{director}"),                # es de titulación, no de inscripción
    ("Una llave { suelta", "{"),
    ("Sin cerrar {formulario", "{formulario"),
])
def test_un_marcador_desconocido_se_rechaza_con_las_opciones(texto, fragmento):
    with pytest.raises(ReglaIncumplida) as error:
        DatosPaso(1, texto).validados(MARCADORES_INSCRIPCION)
    assert error.value.mensaje == (f"El chat no sabe completar «{fragmento}». Entre llaves solo puede ir: "
                                   "{formulario}, {planes}, {coordinador}.")


def test_cada_lista_admite_sus_marcadores():
    texto = "Agenda una cita con la dirección de {carrera} ({director}); {responsable} revisa; {coordinador}."
    assert DatosPaso(2, texto).validados(MARCADORES_TITULACION).instruccion == texto
    with pytest.raises(ReglaIncumplida):
        DatosPaso(2, "El pago: {planes}").validados(MARCADORES_TITULACION)


# --- Requisitos ------------------------------------------------------------------------------------


def test_un_requisito_no_indispensable_puede_tener_plazo():
    requisito = DatosRequisito(" Normas firmadas ", "", " hasta el inicio de clases ", False).validados()
    assert requisito == DatosRequisito("Normas firmadas", None, "hasta el inicio de clases", False)


def test_un_indispensable_no_lleva_plazo():
    with pytest.raises(ReglaIncumplida, match="no lleva plazo"):
        DatosRequisito("Documento de identidad", None, "una semana", True).validados()


def test_el_documento_es_obligatorio():
    with pytest.raises(ReglaIncumplida, match="nombre del documento"):
        DatosRequisito("  ").validados()


# --- Perfiles --------------------------------------------------------------------------------------


@pytest.mark.parametrize("nombre, codigo", [
    ("Alumni UCB", "alumni_ucb"),
    ("Becario de Posgrado 2027", "becario_de_posgrado"),  # el código no admite cifras
    ("  Ñandú -- Ágil  ", "nandu_agil"),
    ("123", "perfil"),
])
def test_el_codigo_sale_del_nombre(nombre, codigo):
    assert codigo_de_perfil(nombre) == codigo


def test_un_perfil_necesita_nombre_y_a_quien_corresponde():
    assert DatosPerfil(" Becario ", " Persona con beca. ").validados() == DatosPerfil("Becario", "Persona con beca.")
    with pytest.raises(ReglaIncumplida, match="nombre del perfil"):
        DatosPerfil("", "Algo").validados()
    with pytest.raises(ReglaIncumplida, match="a quién corresponde"):
        DatosPerfil("Becario", " ").validados()


# --- Contactos -------------------------------------------------------------------------------------


def test_un_contacto_se_normaliza():
    contacto = DatosContacto(1, " Ana Prueba ", "", " Ana@UCB.edu.bo ", "7000 0099").validados()
    assert contacto == DatosContacto(1, "Ana Prueba", None, "ana@ucb.edu.bo", "+59170000099")


@pytest.mark.parametrize("datos, mensaje", [
    (DatosContacto(None, "Ana"), "tema"),
    (DatosContacto(1, " "), "nombre del contacto"),
    (DatosContacto(1, "Ana"), "al menos un correo o un teléfono"),
    (DatosContacto(1, "Ana", correo="ana@ucb"), "forma válida"),
    (DatosContacto(1, "Ana", telefono="123"), "8 dígitos"),
])
def test_un_contacto_invalido_se_rechaza(datos, mensaje):
    with pytest.raises(ReglaIncumplida, match=mensaje):
        datos.validados()
