-- 22: catálogos con id (auditoría del modelo de datos, 10/12/2026).
--
-- Regla común para todos los catálogos: "id" smallint como clave primaria, que es lo
-- que referencian las FK, y "codigo" único y estable, que es lo que usa el código
-- Python (tipo == "modulo", perfil == "alumni"). Antes, unos catálogos usaban codigo
-- como clave y otros no; ahora nadie tiene que recordar cuál es cuál.
--
-- Además:
-- - tipos_contacto (nuevo): el tema de contactos_institucionales deja de ser un CHECK
--   fijo ('titulacion') y pasa a un catálogo ampliable (titulación, administrativo).
-- - permisos + roles_permisos reemplazan a permisos_roles, donde la lista de
--   operaciones vivía dentro de un CHECK. Se quitan las operaciones de las consultas
--   pendientes (tabla eliminada en la 21) y se agregan gestionar_asignaciones y
--   gestionar_configuracion. El responsable académico ahora también ve a los
--   interesados y confirma inscripciones, dentro de su alcance.
-- - Dominios texto_no_vacio y codigo_catalogo: una regla, una definición. Las
--   migraciones siguientes los usan en el resto de las tablas.
--
-- Las columnas que apuntaban a un código pasan a apuntar al id, con el sufijo _id:
--   programas.tipo -> tipo_programa_id            contenidos_academicos.tipo -> tipo_contenido_id
--   pasos_procedimiento.tipo_programa -> tipo_programa_id
--   requisitos_documentos.tipo_programa -> tipo_programa_id
--   descuentos.tipo_programa -> tipo_programa_id   descuentos.perfil -> perfil_id
--   conversaciones.perfil, intereses.perfil, inscripciones.perfil -> perfil_id
--   asignaciones.rol -> rol_id (la 23 lo pasa a usuarios)
--   contactos_institucionales.tema -> tipo_contacto_id
-- descuentos, pasos y requisitos se simplifican en la 24; aquí solo cambian sus FK.

-- 1. Dominios ----------------------------------------------------------------------

CREATE DOMAIN texto_no_vacio  AS text CHECK (btrim(VALUE) <> '');
CREATE DOMAIN codigo_catalogo AS text CHECK (VALUE ~ '^[a-z][a-z_]*$');

-- 2. Se sueltan las FK que apuntan a los códigos (las columnas se reemplazan en 4) --

ALTER TABLE programas             DROP CONSTRAINT programas_tipo_fkey;
ALTER TABLE contenidos_academicos DROP CONSTRAINT contenidos_academicos_tipo_fkey;
ALTER TABLE pasos_procedimiento   DROP CONSTRAINT pasos_procedimiento_tipo_programa_fkey;
ALTER TABLE requisitos_documentos DROP CONSTRAINT requisitos_documentos_tipo_programa_fkey;
ALTER TABLE descuentos            DROP CONSTRAINT descuentos_tipo_programa_fkey;
ALTER TABLE descuentos            DROP CONSTRAINT descuentos_perfil_fkey;
ALTER TABLE conversaciones        DROP CONSTRAINT conversaciones_perfil_fkey;
ALTER TABLE intereses             DROP CONSTRAINT intereses_perfil_fkey;
ALTER TABLE inscripciones         DROP CONSTRAINT inscripciones_perfil_fkey;
ALTER TABLE asignaciones          DROP CONSTRAINT asignaciones_rol_fkey;
DROP TABLE permisos_roles;  -- se reemplaza en 5

-- 3. Cada catálogo recibe su id y pasa a la regla común ------------------------------

-- Agrega "id" numerado en un orden fijo (así una base nueva y la de desarrollo
-- obtienen los mismos ids), lo vuelve identidad y clave primaria, y deja codigo
-- como clave única.
CREATE PROCEDURE pg_temp.dar_id(catalogo text, orden text)
LANGUAGE plpgsql AS $$
BEGIN
    EXECUTE format('ALTER TABLE %I ADD COLUMN id smallint', catalogo);
    EXECUTE format(
        'UPDATE %1$I t SET id = n.numero
         FROM (SELECT codigo, row_number() OVER (ORDER BY %2$s) AS numero FROM %1$I) n
         WHERE n.codigo = t.codigo', catalogo, orden);
    EXECUTE format('ALTER TABLE %I ALTER COLUMN id SET NOT NULL', catalogo);
    EXECUTE format('ALTER TABLE %I ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY', catalogo);
    EXECUTE format('SELECT setval(pg_get_serial_sequence(%L, ''id''), max(id)) FROM %I', catalogo, catalogo);
    EXECUTE format('ALTER TABLE %1$I DROP CONSTRAINT %1$s_pkey', catalogo);
    EXECUTE format('ALTER TABLE %1$I ADD CONSTRAINT %1$s_pkey PRIMARY KEY (id)', catalogo);
    EXECUTE format('ALTER TABLE %1$I ADD CONSTRAINT %1$s_codigo_unico UNIQUE (codigo)', catalogo);
    EXECUTE format('ALTER TABLE %1$I ADD CONSTRAINT %1$s_nombre_unico UNIQUE (nombre)', catalogo);
    EXECUTE format('ALTER TABLE %I ALTER COLUMN codigo TYPE codigo_catalogo', catalogo);
    EXECUTE format('ALTER TABLE %I ALTER COLUMN nombre TYPE texto_no_vacio', catalogo);
END
$$;

CALL pg_temp.dar_id('tipos_programa',
    $$array_position(ARRAY['diplomado','especialidad','maestria','doctorado'], codigo), codigo$$);
CALL pg_temp.dar_id('tipos_contenido_academico',
    $$array_position(ARRAY['modulo','diplomado','trabajo_final'], codigo), codigo$$);
CALL pg_temp.dar_id('perfiles_postulante', 'orden');
CALL pg_temp.dar_id('roles',
    $$array_position(ARRAY['administrador','coordinador','responsable_academico'], codigo), codigo$$);

-- Las comprobaciones que el dominio ya hace se quitan para no repetirlas.
ALTER TABLE tipos_contenido_academico
    DROP CONSTRAINT tipos_contenido_academico_codigo_check,
    DROP CONSTRAINT tipos_contenido_academico_nombre_check;
ALTER TABLE perfiles_postulante ALTER COLUMN descripcion TYPE texto_no_vacio;
ALTER TABLE roles               ALTER COLUMN descripcion TYPE texto_no_vacio;

-- 4. Las columnas que apuntaban al código pasan a apuntar al id ----------------------

-- Agrega la columna nueva con su FK, copia el valor buscando el código en el
-- catálogo, conserva si era obligatoria y elimina la columna vieja.
CREATE PROCEDURE pg_temp.pasar_a_id(tabla text, vieja text, nueva text, catalogo text)
LANGUAGE plpgsql AS $$
DECLARE
    obligatoria boolean;
BEGIN
    SELECT attnotnull INTO obligatoria
    FROM pg_attribute WHERE attrelid = tabla::regclass AND attname = vieja;
    EXECUTE format('ALTER TABLE %I ADD COLUMN %I smallint REFERENCES %I (id)', tabla, nueva, catalogo);
    EXECUTE format('UPDATE %I t SET %I = c.id FROM %I c WHERE c.codigo = t.%I',
                   tabla, nueva, catalogo, vieja);
    IF obligatoria THEN
        EXECUTE format('ALTER TABLE %I ALTER COLUMN %I SET NOT NULL', tabla, nueva);
    END IF;
    EXECUTE format('ALTER TABLE %I DROP COLUMN %I', tabla, vieja);
END
$$;

CALL pg_temp.pasar_a_id('programas',             'tipo',          'tipo_programa_id',  'tipos_programa');
CALL pg_temp.pasar_a_id('pasos_procedimiento',   'tipo_programa', 'tipo_programa_id',  'tipos_programa');
CALL pg_temp.pasar_a_id('requisitos_documentos', 'tipo_programa', 'tipo_programa_id',  'tipos_programa');
CALL pg_temp.pasar_a_id('descuentos',            'tipo_programa', 'tipo_programa_id',  'tipos_programa');
CALL pg_temp.pasar_a_id('contenidos_academicos', 'tipo',          'tipo_contenido_id', 'tipos_contenido_academico');
CALL pg_temp.pasar_a_id('descuentos',            'perfil',        'perfil_id',         'perfiles_postulante');
CALL pg_temp.pasar_a_id('conversaciones',        'perfil',        'perfil_id',         'perfiles_postulante');
CALL pg_temp.pasar_a_id('intereses',             'perfil',        'perfil_id',         'perfiles_postulante');
CALL pg_temp.pasar_a_id('inscripciones',         'perfil',        'perfil_id',         'perfiles_postulante');
CALL pg_temp.pasar_a_id('asignaciones',          'rol',           'rol_id',            'roles');

-- Eliminar una columna elimina también las restricciones e índices que la usaban.
-- Se vuelven a crear con las columnas nuevas, con la misma regla de antes.
ALTER TABLE descuentos
    ADD CONSTRAINT descuentos_contado_para_todos
        CHECK (NOT por_pago_al_contado OR (perfil_id IS NULL AND NOT es_grupal)),
    ADD CONSTRAINT descuentos_un_solo_alcance
        CHECK (convocatoria_id IS NULL OR tipo_programa_id IS NULL);
CREATE UNIQUE INDEX descuentos_vigente_unico
    ON descuentos (convocatoria_id, tipo_programa_id, perfil_id, tipo_descuento) NULLS NOT DISTINCT
    WHERE vigente;
CREATE UNIQUE INDEX pasos_orden_vigente_unico
    ON pasos_procedimiento (tipo_programa_id, orden) NULLS NOT DISTINCT WHERE vigente;
CREATE UNIQUE INDEX asignaciones_unica
    ON asignaciones (usuario_id, rol_id, carrera_id, programa_id) NULLS NOT DISTINCT;
COMMENT ON COLUMN requisitos_documentos.tipo_programa_id IS
    'Vacío: vale para todos los programas. Si un tipo tiene requisitos propios, se usan solo esos.';
COMMENT ON COLUMN pasos_procedimiento.tipo_programa_id IS
    'Vacío: vale para todos los programas. Si un tipo tiene pasos propios, se usan solo esos.';

-- 5. Tipos de contacto institucional ------------------------------------------------

CREATE TABLE tipos_contacto (
    id      smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    codigo  codigo_catalogo NOT NULL CONSTRAINT tipos_contacto_codigo_unico UNIQUE,
    nombre  texto_no_vacio  NOT NULL CONSTRAINT tipos_contacto_nombre_unico UNIQUE
);
INSERT INTO tipos_contacto (codigo, nombre) VALUES
    ('titulacion', 'Titulación'), ('administrativo', 'Administrativo');

ALTER TABLE contactos_institucionales DROP CONSTRAINT contactos_institucionales_tema_check;
CALL pg_temp.pasar_a_id('contactos_institucionales', 'tema', 'tipo_contacto_id', 'tipos_contacto');
CREATE UNIQUE INDEX contactos_institucionales_orden_vigente
    ON contactos_institucionales (tipo_contacto_id, orden) WHERE vigente;

-- 6. Permisos -----------------------------------------------------------------------

CREATE TABLE permisos (
    id           smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    codigo       codigo_catalogo NOT NULL CONSTRAINT permisos_codigo_unico UNIQUE,
    descripcion  texto_no_vacio  NOT NULL
);

CREATE TABLE roles_permisos (
    rol_id      smallint NOT NULL REFERENCES roles (id) ON DELETE CASCADE,
    permiso_id  smallint NOT NULL REFERENCES permisos (id) ON DELETE CASCADE,
    PRIMARY KEY (rol_id, permiso_id)
);

INSERT INTO permisos (codigo, descripcion) VALUES
    ('gestionar_usuarios',      'Crear, editar y desactivar cuentas del panel.'),
    ('gestionar_asignaciones',  'Designar responsables de carreras y de programas.'),
    ('gestionar_configuracion', 'Editar contactos, medios de pago, descuentos, pasos y requisitos.'),
    ('registrar_programa',      'Registrar programas y convocatorias.'),
    ('editar_programa',         'Editar programas y convocatorias.'),
    ('duplicar_programa',       'Crear una convocatoria a partir de otra.'),
    ('publicar_convocatoria',   'Cambiar el estado de la oferta.'),
    ('ver_interesados',         'Ver y exportar personas interesadas.'),
    ('editar_interesados',      'Corregir datos de personas interesadas.'),
    ('confirmar_inscripciones', 'Marcar a una persona como inscrita.'),
    ('enviar_invitaciones',     'Enviar el enlace del grupo a las personas inscritas.'),
    ('importar_planillas',      'Cargar personas desde una planilla Excel.');

-- El administrador solo gestiona cuentas; no toca contenido académico.
INSERT INTO roles_permisos (rol_id, permiso_id)
SELECT r.id, p.id
FROM roles r
JOIN permisos p ON
    (r.codigo = 'administrador' AND p.codigo = 'gestionar_usuarios')
 OR (r.codigo = 'coordinador' AND p.codigo <> 'gestionar_usuarios')
 OR (r.codigo = 'responsable_academico' AND p.codigo IN (
        'registrar_programa', 'editar_programa', 'duplicar_programa', 'publicar_convocatoria',
        'ver_interesados', 'confirmar_inscripciones'));

-- 7. Privilegios: los catálogos los cambia una migración, no la aplicación ----------

GRANT SELECT ON tipos_contacto, permisos, roles_permisos TO chatbot_aplicacion;
REVOKE INSERT, UPDATE, DELETE ON tipos_programa, tipos_contenido_academico, perfiles_postulante,
    tipos_contacto, roles, permisos, roles_permisos FROM chatbot_aplicacion;
