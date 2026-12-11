"""Reglas de acceso del dominio: correo institucional, contraseñas, cargos, permisos y vigencias."""

from datetime import UTC, datetime, timedelta

import pytest

from app.dominio.errores import NoEncontrado, PermisoDenegado, ReglaIncumplida
from app.dominio.seguridad import (
    DatosCuenta,
    EnlaceGuardado,
    SesionGuardada,
    Usuario,
    correo_institucional,
    validar_contrasena,
)

UCB = frozenset({"ucb.edu.bo"})
AHORA = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)


# --- Correo institucional -----------------------------------------------------------------


def test_el_correo_se_normaliza():
    assert correo_institucional("  Ana.Perez@UCB.edu.bo ", UCB) == "ana.perez@ucb.edu.bo"


@pytest.mark.parametrize("correo", [
    "ana@gmail.com",
    "ana@ucb.edu.bo.otro.com",  # termina distinto
    "ana@falso-ucb.edu.bo",  # parecido pero no igual
    "ana@cba.ucb.edu.bo",  # subdominio: decisión del 11/12, solo @ucb.edu.bo
])
def test_solo_se_aceptan_correos_del_dominio_exacto(correo):
    with pytest.raises(ReglaIncumplida, match="institucionales"):
        correo_institucional(correo, UCB)


@pytest.mark.parametrize("correo", ["", "ana", "ana@", "ana@ucb", "a b@ucb.edu.bo", "ana@@ucb.edu.bo"])
def test_un_correo_mal_escrito_se_rechaza(correo):
    with pytest.raises(ReglaIncumplida, match="correo válido"):
        correo_institucional(correo, UCB)


# --- Contraseñas ----------------------------------------------------------------------------


def test_una_frase_larga_es_valida():
    validar_contrasena("caballo correcto batería grapa", "caballo correcto batería grapa", "ana@ucb.edu.bo")


@pytest.mark.parametrize(("contrasena", "mensaje"), [
    ("corta123", "al menos 12"),
    ("x" * 129, "hasta 128"),
    ("Contraseña123", "común"),  # con tilde y mayúscula: igual es común
    ("123456789012", "común"),
    ("aaaaaaaaaaaaaaaa", "muy pocos caracteres"),
    ("ababababababab", "muy pocos caracteres"),
    ("ana.perez-2026-panel", "correo"),
])
def test_contrasenas_rechazadas(contrasena, mensaje):
    with pytest.raises(ReglaIncumplida, match=mensaje):
        validar_contrasena(contrasena, contrasena, "ana.perez@ucb.edu.bo")


def test_las_dos_contrasenas_deben_coincidir():
    with pytest.raises(ReglaIncumplida, match="no coinciden"):
        validar_contrasena("caballo correcto batería", "caballo correcto bateria", "ana@ucb.edu.bo")


def test_no_se_exigen_mayusculas_ni_simbolos():
    # NIST SP 800-63B: las reglas de composición no mejoran la seguridad; la longitud sí.
    validar_contrasena("mi gato duerme en la ventana", "mi gato duerme en la ventana", "ana@ucb.edu.bo")


# --- Datos de una cuenta --------------------------------------------------------------------


def test_el_coordinador_necesita_departamento():
    with pytest.raises(ReglaIncumplida, match="departamento"):
        DatosCuenta("Ana", "ana@ucb.edu.bo", "coordinador").validada(UCB, True)


def test_el_responsable_necesita_carrera():
    with pytest.raises(ReglaIncumplida, match="carrera"):
        DatosCuenta("Ana", "ana@ucb.edu.bo", "responsable_academico", departamento_id=1).validada(UCB, True)


def test_solo_se_conserva_el_cargo_que_corresponde_al_rol():
    datos = DatosCuenta("  Ana   Pérez ", "Ana@UCB.edu.bo", "responsable_academico",
                        departamento_id=1, carrera_id=2).validada(UCB, True)
    assert (datos.nombre, datos.correo, datos.departamento_id, datos.carrera_id) == (
        "Ana Pérez", "ana@ucb.edu.bo", None, 2)
    administrador = DatosCuenta("Luis", "luis@ucb.edu.bo", "administrador", 1, 2).validada(UCB, True)
    assert (administrador.departamento_id, administrador.carrera_id) == (None, None)


def test_el_correo_es_obligatorio_al_dar_acceso_pero_no_al_editar():
    with pytest.raises(ReglaIncumplida, match="correo institucional"):
        DatosCuenta("Ana", "", "administrador").validada(UCB, correo_obligatorio=True)
    assert DatosCuenta("Ana", "", "administrador").validada(UCB, correo_obligatorio=False).correo is None


@pytest.mark.parametrize(("nombre", "mensaje"), [("   ", "nombre"), ("x" * 121, "120")])
def test_nombre_obligatorio_y_con_largo_maximo(nombre, mensaje):
    with pytest.raises(ReglaIncumplida, match=mensaje):
        DatosCuenta(nombre, "ana@ucb.edu.bo", "administrador").validada(UCB, True)


def test_un_rol_desconocido_se_rechaza():
    with pytest.raises(ReglaIncumplida, match="rol"):
        DatosCuenta("Ana", "ana@ucb.edu.bo", "superusuario").validada(UCB, True)  # type: ignore[arg-type]


# --- Permisos y alcance -----------------------------------------------------------------------

RESPONSABLE = Usuario(5, "Ana", "ana@ucb.edu.bo", "responsable_academico",
                      frozenset({"editar_programa"}), frozenset({10, 11}))


def test_sin_el_permiso_se_deniega():
    with pytest.raises(PermisoDenegado):
        RESPONSABLE.exigir_permiso("gestionar_usuarios")


def test_con_permiso_pero_fuera_de_alcance_parece_que_no_existe():
    RESPONSABLE.exigir_permiso_sobre("editar_programa", 10)
    with pytest.raises(NoEncontrado):
        RESPONSABLE.exigir_permiso_sobre("editar_programa", 20)


def test_el_permiso_se_comprueba_antes_que_el_alcance():
    with pytest.raises(PermisoDenegado):
        RESPONSABLE.exigir_permiso_sobre("publicar_convocatoria", 10)


# --- Vigencia de sesiones y enlaces -----------------------------------------------------------


def sesion(**cambios) -> SesionGuardada:
    datos = {"usuario_id": 1, "creada_en": AHORA, "expira_en": AHORA + timedelta(hours=8),
             "ultimo_uso_en": None, "revocada": False, **cambios}
    return SesionGuardada(**datos)


def test_la_sesion_vence_a_las_8_horas_aunque_se_use():
    usada = sesion(ultimo_uso_en=AHORA + timedelta(hours=7, minutes=59))
    assert usada.vigente(AHORA + timedelta(hours=7, minutes=59, seconds=30))
    assert not usada.vigente(AHORA + timedelta(hours=8))


def test_la_sesion_vence_tras_30_minutos_sin_uso():
    assert sesion().vigente(AHORA + timedelta(minutes=29))
    assert not sesion().vigente(AHORA + timedelta(minutes=30))
    assert sesion(ultimo_uso_en=AHORA + timedelta(minutes=20)).vigente(AHORA + timedelta(minutes=45))


def test_una_sesion_revocada_no_vale():
    assert not sesion(revocada=True).vigente(AHORA)


def test_el_enlace_vale_una_vez_y_hasta_su_vencimiento():
    enlace = EnlaceGuardado(1, "activar_cuenta", AHORA + timedelta(hours=48), usado=False)
    assert enlace.vigente(AHORA + timedelta(hours=47))
    assert not enlace.vigente(AHORA + timedelta(hours=48))
    assert not EnlaceGuardado(1, "activar_cuenta", AHORA + timedelta(hours=48), usado=True).vigente(AHORA)
