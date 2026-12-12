"""Casos de uso de interesados e inscripciones (etapa 7), con dobles en memoria.

Ana es responsable de la carrera 1 (programas 10 y 11); el coordinador ve todo el
departamento. Desde la migración 30, Ana hace lo mismo que el coordinador sobre las
personas de su alcance.
"""

from datetime import date

import pytest

from app.aplicacion.panel.puertos import FiltroSeguimiento
from app.dominio.errores import ConflictoDeRevision, NoEncontrado, PermisoDenegado, ReglaIncumplida
from app.dominio.interesados import DatosPersona, DatosSeguimiento

CLAVE = "caballo correcto batería grapa"


def actor(panel, correo):
    return panel.acceso.usuario_de_la_sesion(panel.acceso.ingresar(correo, CLAVE, "10.0.0.1").token)


@pytest.fixture
def panel():
    from tests.dobles_panel import crear_panel
    p = crear_panel()
    b = p.base
    p.coord_id = b.agregar_usuario("Coord", "coord@ucb.edu.bo", "coordinador", contrasena=CLAVE)
    p.ana_id = b.agregar_usuario("Ana", "ana@ucb.edu.bo", "responsable_academico", contrasena=CLAVE)
    b.agregar_usuario("Admin", "admin@ucb.edu.bo", "administrador", contrasena=CLAVE)
    b.estado.departamentos[1]["coordinador"] = p.coord_id
    b.estado.carreras[1]["responsable"] = p.ana_id
    p.v5 = p.agregar_convocatoria(10, 5, estado="inscripciones_abiertas")
    p.borrador = p.agregar_convocatoria(10, 6)
    p.calidad = p.agregar_convocatoria(20, 4, estado="inscripciones_abiertas")  # fuera del alcance de Ana
    p.luis = p.agregar_persona("Luis", "+59170000091", p.v5, perfil_id=2)
    p.marta = p.agregar_persona("Marta", "+59170000092", p.calidad)
    p.futuro = p.agregar_persona("Rosa", "+59170000093", programa_futuro_id=11)
    p.coord, p.ana, p.admin = (actor(p, c) for c in ("coord@ucb.edu.bo", "ana@ucb.edu.bo", "admin@ucb.edu.bo"))
    return p


# --- Listado y alcance -------------------------------------------------------------------------------


def test_cada_uno_ve_las_personas_de_su_alcance(panel):
    assert {f.persona.nombres for f in panel.interesados.listar(panel.coord, FiltroSeguimiento()).filas} == {
        "Luis", "Marta", "Rosa"}
    assert {f.persona.nombres for f in panel.interesados.listar(panel.ana, FiltroSeguimiento()).filas} == {
        "Luis", "Rosa"}


def test_filtros(panel):
    def nombres(filtro):
        return [f.persona.nombres for f in panel.interesados.listar(panel.coord, filtro).filas]
    assert nombres(FiltroSeguimiento(interes_en="futura")) == ["Rosa"]
    assert nombres(FiltroSeguimiento(convocatoria_id=panel.calidad)) == ["Marta"]
    panel.inscribir(panel.luis, panel.v5)
    assert nombres(FiltroSeguimiento(estado_inscripcion="confirmada")) == ["Luis"]


def test_el_listado_no_ofrece_convocatorias_en_borrador(panel):
    listado = panel.interesados.listar(panel.ana, FiltroSeguimiento())
    assert panel.borrador not in [c.id for c in listado.convocatorias]


def test_la_ficha_fuera_del_alcance_no_existe(panel):
    with pytest.raises(NoEncontrado):
        panel.interesados.ficha(panel.ana, panel.marta)
    with pytest.raises(NoEncontrado):
        panel.interesados.ficha(panel.coord, 9999)
    assert panel.interesados.ficha(panel.ana, panel.luis).persona.datos.nombres == "Luis"


def test_el_administrador_no_ve_interesados(panel):
    with pytest.raises(PermisoDenegado):
        panel.interesados.listar(panel.admin, FiltroSeguimiento())


# --- Registrar y editar ------------------------------------------------------------------------------


def test_registrar_una_persona_que_llamo_por_telefono(panel):
    nueva = panel.interesados.registrar(panel.ana, DatosPersona("Carla", "70000094", "Rojas"), panel.v5,
                                        DatosSeguimiento("contactado", "Llamó el viernes"))
    e = panel.base.estado
    assert e.personas[nueva]["canal"] == "panel" and e.personas[nueva]["datos"].telefono == "+59170000094"
    assert e.consentimientos[(nueva, "seguimiento")]["origen"] == "panel"
    [fila] = panel.filas(nueva)
    assert (fila.convocatoria_id, fila.estado_interes, fila.notas) == (panel.v5, "contactado", "Llamó el viernes")


def test_no_se_registra_dos_veces_el_mismo_celular(panel):
    with pytest.raises(ReglaIncumplida, match="Ya hay una persona registrada con ese celular"):
        panel.interesados.registrar(panel.coord, DatosPersona("Otro", "70000091"), panel.v5, DatosSeguimiento())


def test_no_se_registra_en_un_borrador_ni_fuera_del_alcance(panel):
    with pytest.raises(ReglaIncumplida, match="borrador"):
        panel.interesados.registrar(panel.ana, DatosPersona("Carla", "70000094"), panel.borrador, DatosSeguimiento())
    with pytest.raises(NoEncontrado):
        panel.interesados.registrar(panel.ana, DatosPersona("Carla", "70000094"), panel.calidad, DatosSeguimiento())
    assert len(panel.base.estado.personas) == 3


def test_editar_datos_con_revision(panel):
    revision = panel.interesados.ficha(panel.ana, panel.luis).persona.revision
    panel.interesados.editar_persona(panel.ana, panel.luis, revision,
                                     DatosPersona("Luis", "70000091", "Mamani", "luis@ejemplo.com"))
    assert panel.base.estado.personas[panel.luis]["datos"].apellidos == "Mamani"
    with pytest.raises(ConflictoDeRevision):  # la revisión vieja ya no sirve
        panel.interesados.editar_persona(panel.ana, panel.luis, revision, DatosPersona("Luis", "70000091"))


def test_no_se_puede_tomar_el_celular_de_otra_persona(panel):
    with pytest.raises(ReglaIncumplida, match="ya es de otra persona"):
        panel.interesados.editar_persona(panel.coord, panel.luis, 1, DatosPersona("Luis", "70000092"))


def test_seguimiento_y_otro_interes(panel):
    [fila] = panel.filas(panel.luis)
    panel.interesados.editar_seguimiento(panel.ana, panel.luis, fila.interes_id, fila.revision_interes,
                                         DatosSeguimiento("descartado", "No le alcanza el tiempo"))
    with pytest.raises(ConflictoDeRevision):
        panel.interesados.editar_seguimiento(panel.ana, panel.luis, fila.interes_id, fila.revision_interes,
                                             DatosSeguimiento("nuevo"))
    v4 = panel.agregar_convocatoria(11, 4, estado="programada")
    panel.interesados.agregar_interes(panel.ana, panel.luis, v4, DatosSeguimiento())
    assert {f.convocatoria_id for f in panel.filas(panel.luis)} == {panel.v5, v4}
    with pytest.raises(ReglaIncumplida, match="ya tiene registrado"):
        panel.interesados.agregar_interes(panel.ana, panel.luis, v4, DatosSeguimiento())


# --- Inscripción ----------------------------------------------------------------------------------


def test_confirmar_y_retirar_una_inscripcion(panel):
    panel.interesados.confirmar_inscripcion(panel.ana, panel.luis, panel.v5, 2, date(2026, 12, 5))
    [fila] = panel.filas(panel.luis)
    assert fila.estado_inscripcion == "confirmada" and fila.perfil == "Alumni UCB"
    assert fila.confirmado_en.date() == date(2026, 12, 5)
    with pytest.raises(ReglaIncumplida, match="ya está confirmada"):
        panel.interesados.confirmar_inscripcion(panel.ana, panel.luis, panel.v5, 2, None)
    panel.interesados.retirar_inscripcion(panel.ana, panel.luis, panel.v5)
    [fila] = panel.filas(panel.luis)
    assert fila.estado_inscripcion == "retirada" and fila.inscripcion_id is None
    # Se puede volver a confirmar: queda una inscripción nueva y la retirada en el historial.
    panel.interesados.confirmar_inscripcion(panel.ana, panel.luis, panel.v5, 1, None)
    assert len(panel.base.estado.inscripciones) == 2


@pytest.mark.parametrize(("perfil", "mensaje"), [(None, "Elige el perfil"), (3, "Elige el perfil"),
                                                 (999, "Elige el perfil")])
def test_la_inscripcion_exige_un_perfil_activo(panel, perfil, mensaje):
    with pytest.raises(ReglaIncumplida, match=mensaje):
        panel.interesados.confirmar_inscripcion(panel.coord, panel.luis, panel.v5, perfil, None)


def test_la_inscripcion_no_tiene_fecha_futura(panel):
    with pytest.raises(ReglaIncumplida, match="futura"):
        panel.interesados.confirmar_inscripcion(panel.coord, panel.luis, panel.v5, 2, date(2027, 1, 1))


def test_el_interes_futuro_no_se_inscribe(panel):
    with pytest.raises(NoEncontrado):
        panel.interesados.confirmar_inscripcion(panel.coord, panel.futuro, panel.v5, 2, None)


def test_fuera_del_alcance_no_se_inscribe(panel):
    with pytest.raises(NoEncontrado):
        panel.interesados.confirmar_inscripcion(panel.ana, panel.marta, panel.calidad, 2, None)
    assert panel.base.estado.inscripciones == {}
