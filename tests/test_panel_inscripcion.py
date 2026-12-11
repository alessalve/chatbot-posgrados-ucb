"""Casos de uso de pasos, requisitos, titulación, perfiles y contactos, con dobles en memoria."""

import pytest

from app.dominio.errores import NoEncontrado, PermisoDenegado, ReglaIncumplida
from app.dominio.procedimientos import DatosContacto, DatosPaso, DatosPerfil, DatosRequisito
from tests.dobles_panel import crear_panel

CLAVE = "caballo correcto batería grapa"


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
    b.estado.carreras[1]["responsable"] = p.ana_id
    # Como en la base: los generales 3, 5 y 6; los de titulación de Sistemas 1, 2 y 4.
    p.formulario = p.agregar_paso(3, "Completa el formulario: {formulario}")
    p.agregar_paso(5, "Paga el pago inicial: {planes}")
    p.agregar_paso(6, "Sube el comprobante.")
    for orden, texto in ((1, "Verifica Taller de Grado 2."), (2, "Agenda la cita con {director}."),
                         (4, "Sube el formulario de titulación.")):
        p.agregar_paso_titulacion(orden, texto)
    p.identidad = p.agregar_requisito("Documento de identidad", indispensable=True)
    p.contacto = p.agregar_contacto("Registros Académicos")
    p.coord, p.ana, p.admin = (actor(p, c) for c in ("coord@ucb.edu.bo", "ana@ucb.edu.bo", "admin@ucb.edu.bo"))
    return p


# --- Pasos y requisitos de inscripción -----------------------------------------------------------------


def test_los_generales_y_un_tipo_sin_propios(panel):
    generales = panel.inscripcion.pagina(panel.coord, None)
    assert (generales.alcance, [p.datos.orden for p in generales.pasos]) == ("Todos los tipos de programa", [3, 5, 6])
    assert not generales.usa_pasos_generales
    diplomado = panel.inscripcion.pagina(panel.coord, 1)
    assert (diplomado.alcance, diplomado.pasos, diplomado.usa_pasos_generales) == ("Diplomado", [], True)
    assert diplomado.usa_requisitos_generales


def test_un_paso_propio_hace_que_el_tipo_deje_de_usar_los_generales(panel):
    panel.inscripcion.agregar_paso(panel.coord, 2, DatosPaso(1, "Escribe a la coordinación."))
    pagina = panel.inscripcion.pagina(panel.coord, 2)
    assert ([p.datos.instruccion for p in pagina.pasos], pagina.usa_pasos_generales) == (
        ["Escribe a la coordinación."], False)
    assert len(panel.inscripcion.pagina(panel.coord, None).pasos) == 3  # los generales no cambian


def test_el_numero_de_orden_no_se_repite_en_la_misma_lista(panel):
    with pytest.raises(ReglaIncumplida, match="Ya hay un paso con el número 3"):
        panel.inscripcion.agregar_paso(panel.coord, None, DatosPaso(3, "Otro"))
    panel.inscripcion.agregar_paso(panel.coord, 1, DatosPaso(3, "Otro"))  # otra lista: se puede
    panel.inscripcion.editar_paso(panel.coord, panel.formulario, DatosPaso(3, "Mismo número, otro texto"))


def test_eliminar_un_paso_no_renumera_los_demas(panel):
    assert panel.inscripcion.eliminar_paso(panel.coord, panel.formulario) is None
    assert [p.datos.orden for p in panel.inscripcion.pagina(panel.coord, None).pasos] == [5, 6]


def test_un_marcador_de_titulacion_no_vale_en_inscripcion(panel):
    with pytest.raises(ReglaIncumplida, match="«{director}»"):
        panel.inscripcion.agregar_paso(panel.coord, None, DatosPaso(7, "Habla con {director}."))


def test_un_tipo_que_no_existe_no_se_encuentra(panel):
    with pytest.raises(NoEncontrado):
        panel.inscripcion.pagina(panel.coord, 99)
    with pytest.raises(NoEncontrado):
        panel.inscripcion.agregar_paso(panel.coord, 99, DatosPaso(1, "Algo"))


def test_requisitos_sin_documento_repetido(panel):
    nuevo = panel.inscripcion.agregar_requisito(panel.coord, None, DatosRequisito("Normas firmadas", None,
                                                                                    "hasta el inicio", False))
    with pytest.raises(ReglaIncumplida, match="ya está en la lista"):
        panel.inscripcion.agregar_requisito(panel.coord, None, DatosRequisito(" documento de IDENTIDAD "))
    panel.inscripcion.agregar_requisito(panel.coord, 1, DatosRequisito("Documento de identidad"))  # otro tipo
    panel.inscripcion.editar_requisito(panel.coord, nuevo, DatosRequisito("Normas firmadas", "PDF"))
    requisito, alcance = panel.inscripcion.requisito(panel.coord, nuevo)
    assert (requisito.datos.detalle, requisito.datos.plazo_entrega, alcance) == ("PDF", None,
                                                                                 "Todos los tipos de programa")
    assert panel.inscripcion.eliminar_requisito(panel.coord, nuevo) is None
    with pytest.raises(NoEncontrado):
        panel.inscripcion.requisito(panel.coord, nuevo)


# --- Titulación vía diplomado ---------------------------------------------------------------------


def test_el_recorrido_intercala_titulacion_e_inscripcion_como_el_chat(panel):
    pagina = panel.titulacion.pagina(panel.coord, None)  # sin carrera: la primera
    assert (pagina.carrera_id, pagina.carrera) == (1, "Ingeniería de Sistemas")
    assert [(r.origen, r.paso.datos.orden) for r in pagina.recorrido] == [
        ("titulación", 1), ("titulación", 2), ("inscripción", 3), ("titulación", 4), ("inscripción", 5),
        ("inscripción", 6)]


def test_con_el_mismo_numero_va_primero_el_de_titulacion(panel):
    panel.titulacion.agregar(panel.coord, 1, DatosPaso(5, "Prepara el formulario de titulación."))
    pagina = panel.titulacion.pagina(panel.coord, 1)
    assert [r.origen for r in pagina.recorrido if r.paso.datos.orden == 5] == ["titulación", "inscripción"]


def test_el_recorrido_usa_los_pasos_propios_del_diplomado_si_los_tiene(panel):
    panel.inscripcion.agregar_paso(panel.coord, 1, DatosPaso(3, "Formulario de diplomados."))
    recorrido = panel.titulacion.pagina(panel.coord, 1).recorrido
    assert [r.paso.datos.instruccion for r in recorrido if r.origen == "inscripción"] == ["Formulario de diplomados."]


def test_una_carrera_sin_pasos(panel):
    pagina = panel.titulacion.pagina(panel.coord, 2)
    assert (pagina.carrera, pagina.pasos) == ("Ingeniería Industrial", [])
    assert {r.origen for r in pagina.recorrido} == {"inscripción"}  # sin pasos propios de titulación
    nuevo = panel.titulacion.agregar(panel.coord, 2, DatosPaso(1, "Consulta con {responsable}."))
    assert panel.titulacion.paso(panel.coord, nuevo)[1] == "Ingeniería Industrial"
    with pytest.raises(ReglaIncumplida, match="«{formulario}»"):
        panel.titulacion.editar(panel.coord, nuevo, DatosPaso(1, "{formulario}"))
    assert panel.titulacion.eliminar(panel.coord, nuevo) == 2
    with pytest.raises(NoEncontrado):
        panel.titulacion.pagina(panel.coord, 99)


# --- Perfiles ----------------------------------------------------------------------------------------


def test_registrar_un_perfil_lo_pone_al_final_con_su_codigo(panel):
    nuevo = panel.perfiles.registrar(panel.coord, DatosPerfil("Becario de posgrado", "Persona con beca."))
    perfil = panel.perfiles.perfil(panel.coord, nuevo)
    assert (perfil.codigo, perfil.orden, perfil.activo) == ("becario_de_posgrado", 4, True)
    with pytest.raises(ReglaIncumplida, match="Ya hay un perfil con ese nombre"):
        panel.perfiles.registrar(panel.coord, DatosPerfil(" alumni ucb ", "Otro."))
    with pytest.raises(ReglaIncumplida, match="casi igual"):
        panel.perfiles.registrar(panel.coord, DatosPerfil("Becario-de-posgrado", "Otro."))


def test_renombrar_no_cambia_el_codigo(panel):
    panel.perfiles.editar(panel.coord, 2, DatosPerfil("Exalumno UCB", "Egresado."))
    perfil = panel.perfiles.perfil(panel.coord, 2)
    assert (perfil.codigo, perfil.datos.nombre) == ("alumni", "Exalumno UCB")
    panel.perfiles.editar(panel.coord, 2, DatosPerfil("exalumno ucb", "Egresado."))  # su propio nombre: se puede


def test_mover_un_perfil(panel):
    panel.perfiles.mover(panel.coord, 3, "subir")
    assert [p.id for p in panel.perfiles.listar(panel.coord)] == [1, 3, 2]
    panel.perfiles.mover(panel.coord, 1, "subir")  # el primero: no hace nada
    panel.perfiles.mover(panel.coord, 2, "bajar")  # el último: no hace nada
    assert [p.id for p in panel.perfiles.listar(panel.coord)] == [1, 3, 2]


def test_desactivar_y_activar(panel):
    assert panel.perfiles.activar(panel.coord, 2, False) == "Alumni UCB"
    assert not panel.perfiles.perfil(panel.coord, 2).activo
    with pytest.raises(ReglaIncumplida, match="al menos un perfil activo"):
        panel.perfiles.activar(panel.coord, 1, False)  # 3 ya estaba desactivado
    panel.perfiles.activar(panel.coord, 3, True)
    panel.perfiles.activar(panel.coord, 1, False)


def test_un_perfil_que_no_existe(panel):
    for llamada in (lambda: panel.perfiles.perfil(panel.coord, 99),
                    lambda: panel.perfiles.mover(panel.coord, 99, "subir"),
                    lambda: panel.perfiles.activar(panel.coord, 99, True)):
        with pytest.raises(NoEncontrado):
            llamada()


# --- Contactos ---------------------------------------------------------------------------------------


def test_registrar_editar_y_eliminar_un_contacto(panel):
    nuevo = panel.contactos.registrar(panel.coord, DatosContacto(2, "Caja", None, None, "70000099"))
    lista, temas = panel.contactos.listar(panel.coord)
    assert temas == [(1, "Titulación"), (2, "Administrativo")]
    assert [(c.datos.nombre, c.tema) for c in lista] == [("Registros Académicos", "Titulación"),
                                                         ("Caja", "Administrativo")]
    assert lista[1].datos.telefono == "+59170000099"
    panel.contactos.editar(panel.coord, nuevo, DatosContacto(1, "Caja", "Cajera", "caja@ucb.edu.bo"))
    assert panel.contactos.contacto(panel.coord, nuevo)[0].tema == "Titulación"
    assert panel.contactos.eliminar(panel.coord, nuevo) == "Caja"


def test_un_tema_que_no_existe_se_rechaza(panel):
    with pytest.raises(ReglaIncumplida, match="tema del contacto de la lista"):
        panel.contactos.registrar(panel.coord, DatosContacto(9, "Caja", correo="caja@ucb.edu.bo"))


# --- Permisos -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("quien", ["ana", "admin"])
def test_solo_el_coordinador_gestiona_esta_configuracion(panel, quien):
    usuario = getattr(panel, quien)
    llamadas = [
        lambda: panel.inscripcion.pagina(usuario, None),
        lambda: panel.inscripcion.agregar_paso(usuario, None, DatosPaso(9, "Algo")),
        lambda: panel.inscripcion.eliminar_paso(usuario, panel.formulario),
        lambda: panel.inscripcion.agregar_requisito(usuario, None, DatosRequisito("Algo")),
        lambda: panel.titulacion.pagina(usuario, 1),
        lambda: panel.titulacion.agregar(usuario, 1, DatosPaso(9, "Algo")),
        lambda: panel.perfiles.listar(usuario),
        lambda: panel.perfiles.activar(usuario, 2, False),
        lambda: panel.contactos.listar(usuario),
        lambda: panel.contactos.eliminar(usuario, panel.contacto),
    ]
    for llamada in llamadas:
        with pytest.raises(PermisoDenegado):
            llamada()
    assert panel.base.estado.perfiles[2]["activo"] and panel.contacto in panel.base.estado.contactos
