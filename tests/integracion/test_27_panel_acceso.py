"""Restricciones y privilegios del panel administrativo."""
from contextlib import nullcontext

import pytest

from app.adaptadores.salida.postgres.inscripcion import InscripcionPostgres
from tests.integracion.conftest import rechaza
from tests.integracion.test_08_seguridad import usuario
from tests.integracion.test_25_personas_y_revision import persona


def token(bd, usuario_id, huella, finalidad="activar_cuenta"):
    bd.execute("INSERT INTO tokens_acceso (usuario_id, hash_token, finalidad, expira_en) "
               "VALUES (%s,%s,%s,now()+interval '1 hour')", (usuario_id, huella, finalidad))


def test_token_exige_huella_finalidad_y_uso_unico(bd):
    cuenta = usuario(bd)
    consulta = ("INSERT INTO tokens_acceso (usuario_id, hash_token, finalidad, expira_en) "
                "VALUES (%s,%s,%s,now()+interval '1 hour')")
    assert rechaza(bd, consulta, (cuenta, "token-en-claro", "activar_cuenta"))
    assert rechaza(bd, consulta, (cuenta, "a"*64, "otra"))
    token(bd, cuenta, "a"*64)
    assert rechaza(bd, consulta, (cuenta, "a"*64, "activar_cuenta"))
    assert rechaza(bd, "UPDATE tokens_acceso SET usado_en=expira_en")
    bd.execute("UPDATE tokens_acceso SET usado_en=now()")
    assert rechaza(bd, "UPDATE tokens_acceso SET usado_en=NULL")
    bd.execute("DELETE FROM usuarios WHERE id=%s", (cuenta,))
    assert bd.execute("SELECT count(*) FROM tokens_acceso").fetchone() == (0,)


def test_depurar_accesos_respeta_retencion_y_vigencia(bd):
    cuenta = usuario(bd)
    for letra, dias in [('a', -8), ('b', -2), ('c', 2)]:
        bd.execute("INSERT INTO tokens_acceso VALUES (%s,%s,'activar_cuenta',now()-interval '20 days',"
                   "now()+%s*interval '1 day',NULL)", (cuenta, letra*64, dias))
    bd.execute("INSERT INTO sesiones (usuario_id,hash_token,creada_en,expira_en) "
               "SELECT %s,repeat(letra,64),now()-interval '3 days',now()+dias*interval '1 day' "
               "FROM (VALUES ('a',-1),('b',1),('c',2)) t(letra,dias)", (cuenta,))
    bd.execute("UPDATE sesiones SET revocada_en=now() WHERE hash_token=repeat('b',64)")
    bd.execute("SET LOCAL ROLE chatbot_aplicacion")
    assert rechaza(bd,"UPDATE tokens_acceso SET usado_en=creado_en WHERE hash_token=repeat('a',64)")
    bd.execute("CALL depurar_accesos()")
    assert bd.execute("SELECT left(hash_token,1) FROM tokens_acceso ORDER BY 1").fetchall() == [('b',),('c',)]
    assert bd.execute("SELECT left(hash_token,1) FROM sesiones").fetchall() == [('c',)]


def test_perfil_desactivado_desaparece_de_la_oferta(bd):
    edicion = bd.execute("SELECT min(id) FROM convocatorias").fetchone()[0]
    bd.execute("SET LOCAL ROLE chatbot_aplicacion")
    bd.execute("INSERT INTO perfiles_postulante (codigo,nombre,descripcion,orden) "
               "VALUES ('nuevo','Nuevo','Perfil de prueba',99)")
    adaptador = InscripcionPostgres(lambda: nullcontext(bd))
    assert 'nuevo' in [p.codigo for p in adaptador.listar_perfiles(edicion)]
    bd.execute("UPDATE perfiles_postulante SET activo=false WHERE codigo='nuevo'")
    assert 'nuevo' not in [p.codigo for p in adaptador.listar_perfiles(edicion)]
    assert rechaza(bd,"DELETE FROM perfiles_postulante WHERE codigo='nuevo'")


def test_borrado_protege_publicadas_e_intereses_y_retira_hijas(bd):
    publicada, programa = bd.execute("SELECT id,programa_id FROM convocatorias LIMIT 1").fetchone()
    convoc = bd.execute("INSERT INTO convocatorias (programa_id, numero_version, sede, estado_oferta) "
                        "VALUES (%s,99,'Cochabamba','borrador') RETURNING id", (programa,)).fetchone()[0]
    interesado = persona(bd)
    bd.execute("INSERT INTO intereses (interesado_id,convocatoria_id) VALUES (%s,%s)", (interesado,convoc))
    bd.execute("INSERT INTO planes_pago (convocatoria_id,nombre,monto_total) VALUES (%s,'Regular',100)", (convoc,))
    bd.execute("SET LOCAL ROLE chatbot_aplicacion")
    assert rechaza(bd,"DELETE FROM convocatorias WHERE id=%s",(publicada,))
    assert rechaza(bd,"DELETE FROM convocatorias WHERE id=%s",(convoc,))
    bd.execute("RESET ROLE")
    bd.execute("DELETE FROM intereses WHERE interesado_id=%s",(interesado,))
    bd.execute("SET LOCAL ROLE chatbot_aplicacion")
    bd.execute("DELETE FROM convocatorias WHERE id=%s",(convoc,))
    assert bd.execute("SELECT count(*) FROM planes_pago WHERE convocatoria_id=%s",(convoc,)).fetchone() == (0,)


@pytest.mark.parametrize("tabla",["convocatorias","planes_pago","contenidos_academicos","contenidos_docentes",
                                  "docentes","medios_pago","contactos_institucionales","tokens_acceso","sesiones"])
def test_privilegio_selectivo_de_borrado(bd, tabla):
    assert bd.execute("SELECT has_table_privilege('chatbot_aplicacion',%s,'DELETE')", (tabla,)).fetchone()[0]



def test_privilegios_de_acceso_limitan_edicion_y_borrado(bd):
    assert bd.execute("""
        SELECT has_column_privilege('chatbot_aplicacion','tokens_acceso','usado_en','UPDATE'),
               has_column_privilege('chatbot_aplicacion','tokens_acceso','expira_en','UPDATE'),
               has_table_privilege('chatbot_aplicacion','perfiles_postulante','DELETE'),
               has_table_privilege('chatbot_aplicacion','tokens_acceso','TRUNCATE'),
               has_function_privilege('chatbot_aplicacion','depurar_accesos()','EXECUTE')
    """).fetchone() == (True,False,False,False,True)


def test_cascada_limitada_a_hijas_del_borrador(bd):
    reglas = dict(bd.execute("""
        SELECT conrelid::regclass::text, confdeltype FROM pg_constraint
        WHERE contype='f' AND confrelid='convocatorias'::regclass
    """).fetchall())
    for tabla in ('planes_pago','contenidos_academicos','enlaces','archivos'):
        assert reglas[tabla] == 'c'
    for tabla in ('intereses','inscripciones'):
        assert reglas[tabla] in ('a','r')
    for tabla in ('conversaciones','mensajes'):
        assert reglas[tabla] == 'n'
