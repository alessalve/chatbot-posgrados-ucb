"""Casos de uso del contenido académico y de los docentes, con dobles en memoria."""

from dataclasses import replace
from datetime import date

import pytest

from app.dominio.convocatorias import DatosConvocatoria
from app.dominio.docencia import DatosDocente, DatosModulo
from app.dominio.errores import NoEncontrado, PermisoDenegado, ReglaIncumplida
from tests.dobles_panel import crear_panel

CLAVE = "caballo correcto batería grapa"
COMPLETA = DatosConvocatoria(
    5, "Cochabamba", modalidad="virtual", fecha_inicio=date(2026, 12, 7), fecha_fin=date(2027, 3, 22),
    horario="Lunes y miércoles de 19:00 a 22:00", objetivo="Formar profesionales.")


def actor(panel, correo):
    return panel.acceso.usuario_de_la_sesion(panel.acceso.ingresar(correo, CLAVE, "10.0.0.1").token)


@pytest.fixture
def panel():
    p = crear_panel()
    b = p.base
    p.coord_id = b.agregar_usuario("Coord", "coord@ucb.edu.bo", "coordinador", contrasena=CLAVE)
    p.ana_id = b.agregar_usuario("Ana", "ana@ucb.edu.bo", "responsable_academico", contrasena=CLAVE)
    b.agregar_usuario("Admin", "admin@ucb.edu.bo", "administrador", contrasena=CLAVE)
    b.estado.departamentos[1]["coordinador"] = p.coord_id
    b.estado.carreras[1]["responsable"] = p.ana_id  # programas 10 y 11
    p.v5 = p.agregar_convocatoria(10, 5, datos=COMPLETA, estado="inscripciones_abiertas", plan=True, modulos=3)
    p.borrador = p.agregar_convocatoria(10, 6, datos=replace(COMPLETA, numero_version=6), modulos=1)
    p.ajena = p.agregar_convocatoria(20, 4, datos=replace(COMPLETA, numero_version=4), modulos=2)
    p.luis = p.agregar_docente("Ing. Luis Quispe", "Magíster")
    p.maria = p.agregar_docente("Lic. María Ñuflo")
    p.coord, p.ana, p.admin = (actor(p, c) for c in ("coord@ucb.edu.bo", "ana@ucb.edu.bo", "admin@ucb.edu.bo"))
    return p


def nombres(panel, convocatoria_id):
    return [(m.orden, m.datos.nombre) for m in panel.modulos(convocatoria_id)]


# --- Contenido académico ------------------------------------------------------------------------------


def test_un_modulo_nuevo_va_al_final_con_sus_docentes(panel):
    nuevo = panel.academicos.agregar(panel.ana, panel.v5, DatosModulo("Redes", 1, "Qué se ve.", (panel.maria,)))
    assert nombres(panel, panel.v5)[-1] == (4, "Redes")
    contenido, modulo = panel.academicos.modulo(panel.ana, nuevo)
    assert modulo.nombres_docentes == ["Lic. María Ñuflo"] and len(contenido.modulos) == 4


def test_editar_cambia_el_texto_y_deja_exactamente_los_docentes_marcados(panel):
    primero = panel.modulos(panel.v5)[0]
    panel.academicos.editar(panel.ana, primero.id, DatosModulo("Módulo 1", 1, "Texto nuevo.", (panel.luis, panel.maria)))
    panel.academicos.editar(panel.ana, primero.id, DatosModulo("Módulo 1", 1, "Texto nuevo.", (panel.maria,)))
    editado = panel.modulos(panel.v5)[0]
    assert (editado.datos.descripcion, editado.datos.docentes) == ("Texto nuevo.", (panel.maria,))


@pytest.mark.parametrize(("datos", "mensaje"), [
    (DatosModulo("Redes", 9), "tipo de contenido de la lista"),
    (DatosModulo("Redes", 1, None, (999,)), "ya no existe"),
])
def test_tipo_o_docente_inexistente_se_rechaza(panel, datos, mensaje):
    with pytest.raises(ReglaIncumplida, match=mensaje):
        panel.academicos.agregar(panel.ana, panel.v5, datos)
    assert len(panel.modulos(panel.v5)) == 3


def test_subir_y_bajar_intercambian_con_el_vecino(panel):
    m1, m2, m3 = panel.modulos(panel.v5)
    panel.academicos.mover(panel.ana, m3.id, "subir")
    assert nombres(panel, panel.v5) == [(1, "Módulo 1"), (2, "Módulo 3"), (3, "Módulo 2")]
    panel.academicos.mover(panel.ana, m1.id, "bajar")
    assert nombres(panel, panel.v5) == [(1, "Módulo 3"), (2, "Módulo 1"), (3, "Módulo 2")]


def test_en_los_extremos_mover_no_hace_nada(panel):
    m1, _, m3 = panel.modulos(panel.v5)
    panel.academicos.mover(panel.ana, m1.id, "subir")
    panel.academicos.mover(panel.ana, m3.id, "bajar")
    assert nombres(panel, panel.v5) == [(1, "Módulo 1"), (2, "Módulo 2"), (3, "Módulo 3")]


def test_eliminar_corre_los_siguientes_sin_dejar_huecos(panel):
    _, m2, _ = panel.modulos(panel.v5)
    convocatoria_id, nombre = panel.academicos.eliminar(panel.ana, m2.id)
    assert (convocatoria_id, nombre) == (panel.v5, "Módulo 2")
    assert nombres(panel, panel.v5) == [(1, "Módulo 1"), (2, "Módulo 3")]


def test_con_inscripciones_abiertas_no_se_elimina_el_ultimo_modulo(panel):
    for modulo in panel.modulos(panel.v5)[1:]:
        panel.academicos.eliminar(panel.ana, modulo.id)
    with pytest.raises(ReglaIncumplida, match="único módulo"):
        panel.academicos.eliminar(panel.ana, panel.modulos(panel.v5)[0].id)
    assert len(panel.modulos(panel.v5)) == 1


def test_en_borrador_si_se_puede_quedar_sin_modulos(panel):
    panel.academicos.eliminar(panel.ana, panel.modulos(panel.borrador)[0].id)
    assert panel.modulos(panel.borrador) == []


def test_fuera_del_alcance_el_contenido_no_existe(panel):
    ajeno = panel.modulos(panel.ajena)[0]
    with pytest.raises(NoEncontrado):
        panel.academicos.contenido(panel.ana, panel.ajena)
    for operacion in (lambda: panel.academicos.editar(panel.ana, ajeno.id, DatosModulo("X", 1)),
                      lambda: panel.academicos.mover(panel.ana, ajeno.id, "bajar"),
                      lambda: panel.academicos.eliminar(panel.ana, ajeno.id),
                      lambda: panel.academicos.agregar(panel.ana, panel.ajena, DatosModulo("X", 1))):
        with pytest.raises(NoEncontrado):
            operacion()
    assert nombres(panel, panel.ajena) == [(1, "Módulo 1"), (2, "Módulo 2")]


def test_el_coordinador_edita_el_contenido_de_todo_el_departamento(panel):
    panel.academicos.agregar(panel.coord, panel.ajena, DatosModulo("Trabajo final", 3))
    assert nombres(panel, panel.ajena)[-1] == (3, "Trabajo final")


def test_el_administrador_no_toca_el_contenido(panel):
    with pytest.raises(PermisoDenegado):
        panel.academicos.contenido(panel.admin, panel.v5)


# --- Docentes -----------------------------------------------------------------------------------------


def test_registrar_un_docente_y_buscarlo_sin_tildes_ni_mayusculas(panel):
    nuevo = panel.docentes.registrar(panel.ana, DatosDocente("Dra. Rocío Gutiérrez", None, "71234567"))
    assert [d.id for d in panel.docentes.listar(panel.ana, "rocio gutierrez")] == [nuevo]
    assert [d.datos.nombre_completo for d in panel.docentes.listar(panel.ana, "ÑUF")] == ["Lic. María Ñuflo"]
    assert panel.docentes.ficha(panel.ana, nuevo).datos.telefono == "+59171234567"


def test_no_se_registra_dos_veces_el_mismo_nombre(panel):
    with pytest.raises(ReglaIncumplida, match="Ya hay un docente"):
        panel.docentes.registrar(panel.ana, DatosDocente("ing.  luis QUISPE"))
    with pytest.raises(ReglaIncumplida, match="Ya hay un docente"):
        panel.docentes.editar(panel.ana, panel.maria, DatosDocente("Ing. Luis Quispe"))
    panel.docentes.editar(panel.ana, panel.luis, DatosDocente("Ing. Luis Quispe", "Doctor"))  # el mismo: sí


def test_un_docente_que_dicta_no_se_elimina_y_se_dice_donde(panel):
    modulo = panel.modulos(panel.v5)[0]
    panel.academicos.editar(panel.ana, modulo.id, replace(modulo.datos, docentes=(panel.luis,)))
    with pytest.raises(ReglaIncumplida, match="Diplomado en Ciberseguridad · versión 5 · Módulo 1"):
        panel.docentes.eliminar(panel.ana, panel.luis)
    assert panel.docentes.eliminar(panel.ana, panel.maria) == "Lic. María Ñuflo"
    assert [d.id for d in panel.docentes.listar(panel.ana)] == [panel.luis]


def test_el_administrador_no_gestiona_docentes(panel):
    with pytest.raises(PermisoDenegado):
        panel.docentes.listar(panel.admin)
    with pytest.raises(PermisoDenegado):
        panel.docentes.registrar(panel.admin, DatosDocente("Alguien"))


def test_un_docente_inexistente_responde_que_no_existe(panel):
    with pytest.raises(NoEncontrado):
        panel.docentes.ficha(panel.ana, 999)
