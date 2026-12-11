"""Casos de uso de programas y convocatorias, con dobles en memoria."""

from dataclasses import replace
from datetime import date

import pytest

from app.dominio.convocatorias import DatosConvocatoria, DatosPrograma
from app.dominio.errores import ConflictoDeRevision, NoEncontrado, PermisoDenegado, ReglaIncumplida
from tests.dobles_panel import crear_panel

CLAVE = "caballo correcto batería grapa"
COMPLETA = DatosConvocatoria(
    5, "Cochabamba", modalidad="virtual", fecha_inicio=date(2026, 12, 7), fecha_fin=date(2027, 3, 22),
    horario="Lunes y miércoles de 19:00 a 22:00", objetivo="Formar profesionales.", horas_academicas=880,
    duracion="6 meses")


def actor(panel, correo):
    return panel.acceso.usuario_de_la_sesion(panel.acceso.ingresar(correo, CLAVE, "10.0.0.1").token)


@pytest.fixture
def panel():
    p = crear_panel()
    b = p.base
    p.coord_id = b.agregar_usuario("Coord", "coord@ucb.edu.bo", "coordinador", contrasena=CLAVE)
    p.ana_id = b.agregar_usuario("Ana", "ana@ucb.edu.bo", "responsable_academico", contrasena=CLAVE)
    p.beto_id = b.agregar_usuario("Beto", "beto@ucb.edu.bo", "responsable_academico", contrasena=CLAVE)
    p.admin_id = b.agregar_usuario("Admin", "admin@ucb.edu.bo", "administrador", contrasena=CLAVE)
    b.estado.departamentos[1]["coordinador"] = p.coord_id
    b.estado.carreras[1]["responsable"] = p.ana_id  # programas 10 y 11
    b.estado.carreras[2]["responsable"] = p.beto_id  # programa 20
    p.v5 = p.agregar_convocatoria(10, 5, datos=COMPLETA, estado="inscripciones_abiertas", plan=True, modulos=6,
                                  intereses=3)
    p.ajena = p.agregar_convocatoria(20, 4, datos=replace(COMPLETA, numero_version=4))
    p.coord, p.ana, p.admin = (actor(p, c) for c in ("coord@ucb.edu.bo", "ana@ucb.edu.bo", "admin@ucb.edu.bo"))
    return p


def estado_de(panel, convocatoria_id):
    return panel.base.estado.convocatorias[convocatoria_id]


# --- Alcance ---------------------------------------------------------------------------------------


def test_cada_quien_ve_solo_las_convocatorias_a_su_cargo(panel):
    assert {f.programa_id for f in panel.convocatorias.listar(panel.coord)} == {10, 20}
    assert {f.programa_id for f in panel.convocatorias.listar(panel.ana)} == {10}


def test_filtros_por_programa_y_estado(panel):
    assert [f.id for f in panel.convocatorias.listar(panel.coord, programa_id=20)] == [panel.ajena]
    assert [f.id for f in panel.convocatorias.listar(panel.coord, estado="borrador")] == [panel.ajena]


def test_una_convocatoria_de_otra_carrera_parece_no_existir(panel):
    with pytest.raises(NoEncontrado):
        panel.convocatorias.ficha(panel.ana, panel.ajena)
    with pytest.raises(NoEncontrado):
        panel.convocatorias.editar(panel.ana, panel.ajena, 1, replace(COMPLETA, numero_version=4))


def test_el_administrador_no_gestiona_convocatorias(panel):
    with pytest.raises(PermisoDenegado):
        panel.convocatorias.listar(panel.admin)


# --- Crear y editar ---------------------------------------------------------------------------------


def test_crear_sugiere_la_siguiente_version_y_la_sede(panel):
    formulario = panel.convocatorias.formulario_nueva(panel.ana, 10)
    assert (formulario.datos.numero_version, formulario.datos.sede) == (6, "Cochabamba")


def test_una_convocatoria_nueva_nace_en_borrador(panel):
    nueva = panel.convocatorias.crear(panel.ana, 11, DatosConvocatoria(1, "Cochabamba"))
    assert estado_de(panel, nueva)["estado"] == "borrador"


def test_no_se_repite_el_numero_de_version(panel):
    with pytest.raises(ReglaIncumplida, match="ya tiene una versión 5"):
        panel.convocatorias.crear(panel.ana, 10, DatosConvocatoria(5, "Cochabamba"))


def test_editar_guarda_y_sube_la_revision(panel):
    panel.convocatorias.editar(panel.ana, panel.v5, 1, replace(COMPLETA, horario="Sábados de 8:00 a 12:00"))
    guardada = estado_de(panel, panel.v5)
    assert guardada["datos"].horario == "Sábados de 8:00 a 12:00" and guardada["revision"] == 2


def test_dos_personas_editando_lo_mismo_la_segunda_recibe_el_aviso(panel):
    # Ana y el coordinador abrieron la convocatoria con la revisión 1.
    panel.convocatorias.editar(panel.ana, panel.v5, 1, replace(COMPLETA, horario="Sábados"))
    with pytest.raises(ConflictoDeRevision):
        panel.convocatorias.editar(panel.coord, panel.v5, 1, replace(COMPLETA, horario="Domingos"))
    assert estado_de(panel, panel.v5)["datos"].horario == "Sábados"  # no se pisaron los cambios de Ana


def test_una_convocatoria_abierta_no_puede_quedar_sin_lo_que_el_chat_responde(panel):
    with pytest.raises(ReglaIncumplida, match="no puede faltar: la fecha de inicio"):
        panel.convocatorias.editar(panel.ana, panel.v5, 1, replace(COMPLETA, fecha_inicio=None))


def test_publicada_la_version_no_cambia(panel):
    with pytest.raises(ReglaIncumplida, match="borrador"):
        panel.convocatorias.editar(panel.ana, panel.v5, 1, replace(COMPLETA, numero_version=7))


# --- Estados ------------------------------------------------------------------------------------------


def test_la_ficha_lista_los_destinos_con_lo_que_falta(panel):
    borrador = panel.convocatorias.crear(panel.ana, 11, DatosConvocatoria(1, "Cochabamba", objetivo="Formar"))
    ficha = panel.convocatorias.ficha(panel.ana, borrador)
    assert {d.estado: d.falta for d in ficha.destinos} == {
        "programada": ["la modalidad"],
        "inscripciones_abiertas": ["la modalidad", "la fecha de inicio", "la fecha de conclusión", "el horario",
                                   "el plan de pago", "al menos un módulo en el contenido académico"]}
    assert ficha.se_puede_eliminar


def test_publicar_una_convocatoria_completa(panel):
    v6, _ = panel.convocatorias.duplicar(panel.ana, panel.v5)
    panel.convocatorias.editar(panel.ana, v6, 1, replace(COMPLETA, numero_version=6, fecha_inicio=date(2027, 7, 5),
                                                         fecha_fin=date(2027, 12, 20)))
    panel.convocatorias.cambiar_estado(panel.ana, v6, 2, "inscripciones_abiertas")
    assert estado_de(panel, v6)["estado"] == "inscripciones_abiertas"


def test_no_se_publica_si_falta_algo(panel):
    v6, _ = panel.convocatorias.duplicar(panel.ana, panel.v5)  # sin fechas
    with pytest.raises(ReglaIncumplida, match="falta: la fecha de inicio, la fecha de conclusión"):
        panel.convocatorias.cambiar_estado(panel.ana, v6, 1, "inscripciones_abiertas")
    assert estado_de(panel, v6)["estado"] == "borrador"


def test_cambiar_de_estado_con_una_revision_vieja_da_conflicto(panel):
    panel.convocatorias.editar(panel.ana, panel.v5, 1, COMPLETA)
    with pytest.raises(ConflictoDeRevision):
        panel.convocatorias.cambiar_estado(panel.coord, panel.v5, 1, "inscripciones_cerradas")


def test_publicar_exige_su_permiso(panel):
    sin_publicar = replace(panel.ana, permisos=panel.ana.permisos - {"publicar_convocatoria"})
    with pytest.raises(PermisoDenegado):
        panel.convocatorias.cambiar_estado(sin_publicar, panel.v5, 1, "inscripciones_cerradas")


# --- Duplicar y eliminar ---------------------------------------------------------------------------------


def test_duplicar_copia_contenido_y_plan_pero_no_fechas_ni_estado(panel):
    v6, numero = panel.convocatorias.duplicar(panel.ana, panel.v5)
    copia = estado_de(panel, v6)
    assert numero == 6 and copia["estado"] == "borrador" and v6 in panel.base.estado.planes and len(panel.modulos(v6)) == 6
    assert (copia["datos"].fecha_inicio, copia["datos"].fecha_fin) == (None, None)
    assert copia["datos"].objetivo == COMPLETA.objetivo and copia["intereses"] == 0


def test_eliminar_un_borrador(panel):
    v6, _ = panel.convocatorias.duplicar(panel.ana, panel.v5)
    assert panel.convocatorias.eliminar(panel.ana, v6) == "Diplomado en Ciberseguridad (versión 6)"
    assert v6 not in panel.base.estado.convocatorias


def test_una_convocatoria_publicada_no_se_elimina(panel):
    with pytest.raises(ReglaIncumplida, match="cancela"):
        panel.convocatorias.eliminar(panel.ana, panel.v5)


def test_un_borrador_con_interesados_no_se_elimina(panel):
    estado_de(panel, panel.ajena)["intereses"] = 1
    coord = panel.coord
    with pytest.raises(ReglaIncumplida, match="interesadas"):
        panel.convocatorias.eliminar(coord, panel.ajena)


# --- Programas y asignaciones -------------------------------------------------------------------------------


def test_la_responsable_registra_programas_solo_en_su_carrera(panel):
    _, lugares = panel.programas.opciones(panel.ana)
    assert [(l.departamento_id, l.carrera_id) for l in lugares] == [(1, 1)]
    with pytest.raises(ReglaIncumplida, match="de la lista"):
        panel.programas.registrar(panel.ana, DatosPrograma("Diplomado en Calidad Total", 1, 2), 1)
    nuevo = panel.programas.registrar(panel.ana, DatosPrograma("Diplomado en Nube", 1, 1), 1)
    assert panel.base.estado.programas[nuevo] == 1
    # En la siguiente solicitud el programa ya está en su alcance (por su carrera).
    assert nuevo in actor(panel, "ana@ucb.edu.bo").programas


def test_el_coordinador_registra_programas_del_departamento(panel):
    nuevo = panel.programas.registrar(panel.coord, DatosPrograma("Maestría en Ingeniería", 2, None), 1)
    assert nuevo in actor(panel, "coord@ucb.edu.bo").programas


def test_no_se_repite_el_nombre_de_un_programa(panel):
    with pytest.raises(ReglaIncumplida, match="Ya existe"):
        panel.programas.registrar(panel.coord, DatosPrograma("diplomado en redes", 1, 1), 1)


def test_asignar_un_programa_a_otro_responsable_amplia_su_alcance(panel):
    panel.programas.asignar(panel.coord, 20, panel.ana_id)
    assert 20 in actor(panel, "ana@ucb.edu.bo").programas
    fila = next(f for f in panel.programas.responsables(panel.coord)[0] if f.programa.id == 20)
    assert (fila.responsable_de_carrera, [p.nombre for p in fila.asignados]) == ("Beto", ["Ana"])
    panel.programas.quitar(panel.coord, 20, panel.ana_id)
    assert 20 not in actor(panel, "ana@ucb.edu.bo").programas


def test_solo_se_asigna_a_responsables_academicos_activos(panel):
    with pytest.raises(ReglaIncumplida, match="responsable académico activo"):
        panel.programas.asignar(panel.coord, 20, panel.admin_id)


def test_la_responsable_no_gestiona_asignaciones(panel):
    with pytest.raises(PermisoDenegado):
        panel.programas.responsables(panel.ana)
