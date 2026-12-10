-- 23: usuarios con rol, contactos académicos como referencias y alcance del panel
-- (auditoría del modelo de datos, 10/12/2026).
--
-- Antes, el nombre y el teléfono del coordinador estaban copiados en departamentos, y
-- los del responsable académico en carreras. Si la persona cambiaba de número, había
-- que corregirlo en cada fila (dependencia transitiva). Ahora cada persona es un
-- usuario, y departamentos y carreras apuntan a ella:
--   departamentos.coordinador_nombre/_telefono        -> coordinador_id -> usuarios
--   carreras.responsable_academico_nombre/_telefono   -> responsable_academico_id -> usuarios
--
-- usuarios:
-- - rol_id: un rol por persona (antes se repetía en cada asignación).
-- - correo_publico y telefono_publico: los que entrega el chat. El correo de inicio de
--   sesión es privado: publicarlo facilitaría que alguien pruebe contraseñas contra esa
--   cuenta.
-- - correo y hash_contrasena pasan a ser opcionales: una persona puede existir como
--   contacto antes de tener acceso al panel. Así se convierten los contactos que ya
--   estaban cargados, que no tienen correo de inicio de sesión ni contraseña. Cuando
--   exista el panel, el administrador registra el correo y la persona crea su
--   contraseña. Sin contraseña no hay forma de iniciar sesión.
-- - Se quitan departamento_id (se deduce de lo que la persona coordina o de la carrera
--   que tiene a cargo), intentos_fallidos y bloqueado_hasta (el freno a los intentos
--   de contraseña lo hará la aplicación) y version (cada cuenta la edita solo el
--   administrador; no hay ediciones simultáneas que proteger).
--
-- departamentos.correo_coordinacion: el buzón institucional de la coordinación. No
-- cambia aunque cambie el coordinador; si existe, el chat lo entrega en lugar del
-- correo público del coordinador.
--
-- asignaciones queda solo para el alcance por programa (por ejemplo, una maestría sin
-- carrera a cargo de un responsable). El alcance por carrera ya lo da
-- carreras.responsable_academico_id, y el del coordinador, departamentos.coordinador_id.
--
-- Vistas nuevas, para que cada regla viva en un solo lugar:
-- - alcance_programas: qué programas puede ver y editar cada usuario en el panel.
-- - contactos_academicos: el contacto de cada programa, tal como lo entrega el chat.

-- 0. Esta migración supone que todavía no hay cuentas del panel ----------------------

DO $verificar$
BEGIN
    IF EXISTS (SELECT 1 FROM usuarios) OR EXISTS (SELECT 1 FROM asignaciones) THEN
        RAISE EXCEPTION 'La migración 23 supone que aún no hay usuarios ni asignaciones: '
                        'el panel todavía no existe.';
    END IF;
END
$verificar$;

-- 1. Dominios ------------------------------------------------------------------------

CREATE DOMAIN telefono_e164      AS text CHECK (VALUE ~ '^\+[1-9][0-9]{7,14}$');
CREATE DOMAIN correo_electronico AS text
    CHECK (VALUE ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$');

-- 2. Usuarios ------------------------------------------------------------------------

DROP TABLE asignaciones;  -- se recrea simplificada en 6; dependía de usuarios.departamento_id

ALTER TABLE usuarios
    DROP CONSTRAINT usuarios_id_departamento_unico,
    DROP CONSTRAINT usuarios_correo_check,
    DROP CONSTRAINT usuarios_nombre_check,
    DROP COLUMN departamento_id,
    DROP COLUMN intentos_fallidos,
    DROP COLUMN bloqueado_hasta,
    DROP COLUMN version,
    ALTER COLUMN nombre TYPE texto_no_vacio,
    ALTER COLUMN correo TYPE correo_electronico,
    ALTER COLUMN correo DROP NOT NULL,
    ALTER COLUMN hash_contrasena DROP NOT NULL,
    ADD COLUMN correo_publico   correo_electronico,
    ADD COLUMN telefono_publico telefono_e164,
    ADD COLUMN rol_id smallint NOT NULL REFERENCES roles (id),
    -- Una contraseña sin correo no serviría para iniciar sesión.
    ADD CONSTRAINT usuarios_contrasena_con_correo
        CHECK (hash_contrasena IS NULL OR correo IS NOT NULL);
CREATE INDEX usuarios_rol ON usuarios (rol_id);

-- Verifica que el usuario de una columna tenga el rol esperado. Se reutiliza en 3
-- disparadores. Uso: EXECUTE FUNCTION exigir_rol('<columna>', '<código del rol>').
CREATE FUNCTION exigir_rol() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    usuario bigint := (to_jsonb(NEW) ->> TG_ARGV[0])::bigint;
BEGIN
    IF usuario IS NOT NULL AND NOT EXISTS (
        SELECT 1
        FROM usuarios u
        JOIN roles r ON r.id = u.rol_id
        WHERE u.id = usuario AND r.codigo = TG_ARGV[1]
    ) THEN
        RAISE EXCEPTION 'El usuario % no tiene el rol «%».', usuario, TG_ARGV[1]
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END
$$;

-- 3. Departamentos y carreras apuntan a la persona -----------------------------------

ALTER TABLE departamentos
    ADD COLUMN correo_coordinacion correo_electronico,
    ADD COLUMN coordinador_id bigint REFERENCES usuarios (id) ON DELETE SET NULL;
ALTER TABLE carreras
    ADD COLUMN responsable_academico_id bigint REFERENCES usuarios (id) ON DELETE SET NULL;
CREATE INDEX departamentos_coordinador ON departamentos (coordinador_id);
CREATE INDEX carreras_responsable ON carreras (responsable_academico_id);

-- 4. Los contactos ya cargados pasan a ser usuarios ----------------------------------

-- Una cuenta por persona y rol, aunque esté a cargo de varias carreras. Sin correo de
-- inicio de sesión ni contraseña: todavía no tienen acceso al panel.
INSERT INTO usuarios (nombre, telefono_publico, rol_id)
SELECT coordinador_nombre, max(coordinador_telefono), (SELECT id FROM roles WHERE codigo = 'coordinador')
FROM departamentos
WHERE coordinador_nombre IS NOT NULL
GROUP BY coordinador_nombre;

INSERT INTO usuarios (nombre, telefono_publico, rol_id)
SELECT responsable_academico_nombre, max(responsable_academico_telefono),
       (SELECT id FROM roles WHERE codigo = 'responsable_academico')
FROM carreras
WHERE responsable_academico_nombre IS NOT NULL
GROUP BY responsable_academico_nombre;

UPDATE departamentos d
SET coordinador_id = u.id
FROM usuarios u JOIN roles r ON r.id = u.rol_id
WHERE r.codigo = 'coordinador' AND u.nombre = d.coordinador_nombre;

UPDATE carreras c
SET responsable_academico_id = u.id
FROM usuarios u JOIN roles r ON r.id = u.rol_id
WHERE r.codigo = 'responsable_academico' AND u.nombre = c.responsable_academico_nombre;

-- Al eliminar las columnas se eliminan también sus restricciones
-- (departamentos_telefono_con_nombre, carreras_telefono_con_nombre y las de formato).
ALTER TABLE departamentos DROP COLUMN coordinador_nombre, DROP COLUMN coordinador_telefono;
ALTER TABLE carreras DROP COLUMN responsable_academico_nombre, DROP COLUMN responsable_academico_telefono;

-- 5. Cada referencia exige el rol que corresponde ------------------------------------

CREATE TRIGGER departamentos_coordinador_con_rol
    BEFORE INSERT OR UPDATE OF coordinador_id ON departamentos
    FOR EACH ROW EXECUTE FUNCTION exigir_rol('coordinador_id', 'coordinador');
CREATE TRIGGER carreras_responsable_con_rol
    BEFORE INSERT OR UPDATE OF responsable_academico_id ON carreras
    FOR EACH ROW EXECUTE FUNCTION exigir_rol('responsable_academico_id', 'responsable_academico');

-- 6. Asignaciones: solo el alcance por programa --------------------------------------

CREATE TABLE asignaciones (
    usuario_id   bigint NOT NULL REFERENCES usuarios (id) ON DELETE CASCADE,
    programa_id  bigint NOT NULL REFERENCES programas (id) ON DELETE CASCADE,
    creada_en    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (usuario_id, programa_id)
);
CREATE INDEX asignaciones_programa ON asignaciones (programa_id);
CREATE TRIGGER asignaciones_usuario_con_rol
    BEFORE INSERT OR UPDATE OF usuario_id ON asignaciones
    FOR EACH ROW EXECUTE FUNCTION exigir_rol('usuario_id', 'responsable_academico');

-- 7. Vistas ----------------------------------------------------------------------------

-- El coordinador ve los programas de su departamento; el responsable, los de su
-- carrera y los que tiene asignados. Las cuentas desactivadas no ven nada. El panel
-- exige además que el rol tenga el permiso de la operación.
CREATE VIEW alcance_programas AS
SELECT a.usuario_id, a.programa_id
FROM (
    SELECT d.coordinador_id AS usuario_id, p.id AS programa_id
    FROM departamentos d JOIN programas p ON p.departamento_id = d.id
    UNION
    SELECT c.responsable_academico_id, p.id
    FROM carreras c JOIN programas p ON p.carrera_id = c.id
    UNION
    SELECT usuario_id, programa_id FROM asignaciones
) a
JOIN usuarios u ON u.id = a.usuario_id AND u.activo;

-- El contacto académico de cada programa: el responsable de su carrera y el
-- coordinador de su departamento. Solo usa los datos públicos: el correo de inicio de
-- sesión nunca sale de aquí.
CREATE VIEW contactos_academicos AS
SELECT
    p.id                                              AS programa_id,
    r.nombre                                          AS responsable_nombre,
    r.correo_publico                                  AS responsable_correo,
    r.telefono_publico                                AS responsable_telefono,
    k.nombre                                          AS coordinador_nombre,
    coalesce(d.correo_coordinacion, k.correo_publico) AS coordinador_correo,
    k.telefono_publico                                AS coordinador_telefono
FROM programas p
JOIN departamentos d ON d.id = p.departamento_id
LEFT JOIN carreras c ON c.id = p.carrera_id
LEFT JOIN usuarios r ON r.id = c.responsable_academico_id AND r.activo
LEFT JOIN usuarios k ON k.id = d.coordinador_id AND k.activo;

-- 8. Privilegios ---------------------------------------------------------------------

-- asignaciones es ahora una tabla intermedia: quitar a alguien de un programa borra
-- la fila (como en las demás tablas intermedias, migración 08).
GRANT DELETE ON asignaciones TO chatbot_aplicacion;
-- Las vistas se leen; no se escribe a través de ellas.
GRANT SELECT ON alcance_programas, contactos_academicos TO chatbot_aplicacion;
REVOKE INSERT, UPDATE, DELETE ON alcance_programas, contactos_academicos FROM chatbot_aplicacion;
