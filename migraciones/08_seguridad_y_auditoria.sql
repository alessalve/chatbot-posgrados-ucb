-- 08: usuarios del panel, permisos por operación y alcance, sesiones, auditoría y
-- un rol de base de datos con permisos mínimos para la aplicación.
--
-- Correcciones del análisis del 30/11/2026 incorporadas aquí:
--   2  la aplicación deja de usar el dueño del esquema (que era superusuario)
--   9  una asignación no se repite y su carrera o programa es del departamento del usuario
--   10 correo único sin distinguir mayúsculas; control de intentos fallidos
--   11 la auditoría registra también tablas con clave de texto
-- Decisión del 30/11/2026: el responsable académico registra, edita y duplica los
-- programas de su alcance (por ejemplo, toda la carrera de Ingeniería de Sistemas).

-- --- Roles y permisos por operación ------------------------------------------------

CREATE TABLE roles (
    codigo text PRIMARY KEY,
    nombre text NOT NULL,
    descripcion text NOT NULL
);

INSERT INTO roles (codigo, nombre, descripcion)
VALUES
    ('administrador', 'Administrador', 'Gestiona las cuentas y asignaciones de su departamento.'),
    ('coordinador', 'Coordinador de posgrado',
     'Gestiona programas, interesados, inscripciones, invitaciones y planillas de su alcance.'),
    ('responsable_academico', 'Responsable académico',
     'Registra, edita y duplica los programas de su alcance y atiende sus consultas académicas.');

CREATE TABLE permisos_roles (
    rol text NOT NULL REFERENCES roles (codigo),
    operacion text NOT NULL CHECK (operacion IN (
        'gestionar_usuarios',
        'registrar_programa', 'editar_programa', 'duplicar_programa', 'publicar_convocatoria',
        'ver_interesados', 'editar_interesados',
        'atender_consultas_academicas', 'atender_consultas_administrativas',
        'confirmar_inscripciones', 'enviar_invitaciones', 'importar_planillas', 'exportar_planillas'
    )),
    PRIMARY KEY (rol, operacion)
);

INSERT INTO permisos_roles (rol, operacion)
SELECT 'administrador', o FROM unnest(ARRAY['gestionar_usuarios']) o
UNION ALL
SELECT 'coordinador', o FROM unnest(ARRAY[
    'registrar_programa', 'editar_programa', 'duplicar_programa', 'publicar_convocatoria',
    'ver_interesados', 'editar_interesados',
    'atender_consultas_academicas', 'atender_consultas_administrativas',
    'confirmar_inscripciones', 'enviar_invitaciones', 'importar_planillas', 'exportar_planillas']) o
UNION ALL
SELECT 'responsable_academico', o FROM unnest(ARRAY[
    'registrar_programa', 'editar_programa', 'duplicar_programa',
    'atender_consultas_academicas']) o;

-- --- Usuarios ------------------------------------------------------------------------

-- Permite exigir que el programa de una asignación sea del departamento del usuario.
ALTER TABLE programas ADD CONSTRAINT programas_id_departamento_unico UNIQUE (id, departamento_id);

-- La contraseña nunca se guarda: solo su hash Argon2id. Tras varios intentos fallidos
-- la cuenta se bloquea un tiempo (OWASP, protección contra adivinación).
CREATE TABLE usuarios (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre text NOT NULL CHECK (btrim(nombre) <> ''),
    correo text NOT NULL CHECK (correo ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$'),
    hash_contrasena text NOT NULL CHECK (hash_contrasena LIKE '$argon2id$%'),
    departamento_id bigint NOT NULL REFERENCES departamentos (id),
    activo boolean NOT NULL DEFAULT true,
    intentos_fallidos integer NOT NULL DEFAULT 0 CHECK (intentos_fallidos >= 0),
    bloqueado_hasta timestamptz,
    creado_en timestamptz NOT NULL DEFAULT now(),
    ultimo_acceso_en timestamptz,
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    CONSTRAINT usuarios_id_departamento_unico UNIQUE (id, departamento_id)
);

CREATE UNIQUE INDEX usuarios_correo_unico ON usuarios (lower(correo));

-- Rol de un usuario y su alcance: sin carrera ni programa, todo su departamento; con
-- carrera, todos los programas de esa carrera (también los que registre después);
-- con programa, solo ese. Las claves compuestas obligan a que la carrera y el
-- programa sean del mismo departamento del usuario.
CREATE TABLE asignaciones (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    usuario_id bigint NOT NULL,
    departamento_id bigint NOT NULL,
    rol text NOT NULL REFERENCES roles (codigo),
    carrera_id bigint,
    programa_id bigint,
    creada_en timestamptz NOT NULL DEFAULT now(),
    -- Si cambia el departamento del usuario, sus asignaciones lo siguen; si alguna
    -- deja de ser válida en el nuevo departamento, el cambio se rechaza.
    CONSTRAINT asignaciones_usuario_fkey FOREIGN KEY (usuario_id, departamento_id)
        REFERENCES usuarios (id, departamento_id) ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT asignaciones_carrera_del_departamento_fkey FOREIGN KEY (carrera_id, departamento_id)
        REFERENCES carreras (id, departamento_id),
    CONSTRAINT asignaciones_programa_del_departamento_fkey FOREIGN KEY (programa_id, departamento_id)
        REFERENCES programas (id, departamento_id),
    CONSTRAINT asignaciones_un_solo_alcance CHECK (carrera_id IS NULL OR programa_id IS NULL)
);

CREATE UNIQUE INDEX asignaciones_unica
    ON asignaciones (usuario_id, rol, carrera_id, programa_id) NULLS NOT DISTINCT;

-- El token de sesión nunca se guarda en claro: solo su SHA-256.
CREATE TABLE sesiones (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    usuario_id bigint NOT NULL REFERENCES usuarios (id) ON DELETE CASCADE,
    hash_token char(64) NOT NULL UNIQUE CHECK (hash_token ~ '^[0-9a-f]{64}$'),
    creada_en timestamptz NOT NULL DEFAULT now(),
    expira_en timestamptz NOT NULL,
    ultimo_uso_en timestamptz,
    revocada_en timestamptz,
    CONSTRAINT sesiones_expira_despues CHECK (expira_en > creada_en)
);

CREATE INDEX sesiones_usuario ON sesiones (usuario_id);

-- --- Auditoría ---------------------------------------------------------------------------

-- La escribe el caso de uso en la misma transacción que el cambio (un trigger no
-- conoce al usuario del panel ni el motivo). La aplicación solo puede agregar y leer.
-- Solo guarda los campos que cambiaron. Al borrar los datos de una persona a su pedido
-- se registra el hecho, pero no los datos borrados.
CREATE TABLE auditoria (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tabla text NOT NULL CHECK (btrim(tabla) <> ''),
    registro_id bigint,
    registro_clave text,  -- para tablas con clave de texto (perfiles, tipos de programa)
    accion text NOT NULL CHECK (accion IN (
        'crear', 'modificar', 'desactivar', 'duplicar', 'publicar', 'importar',
        'eliminar_datos_personales'
    )),
    datos_antes jsonb,
    datos_despues jsonb,
    motivo text,
    usuario_id bigint NOT NULL REFERENCES usuarios (id),
    fecha timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT auditoria_un_registro CHECK ((registro_id IS NULL) <> (registro_clave IS NULL)),
    -- Modificar o desactivar exige decir por qué (por ejemplo, una postergación).
    CONSTRAINT auditoria_motivo_de_cambios CHECK (
        accion NOT IN ('modificar', 'desactivar') OR btrim(coalesce(motivo, '')) <> ''
    ),
    CONSTRAINT auditoria_sin_datos_borrados CHECK (
        accion <> 'eliminar_datos_personales' OR (datos_antes IS NULL AND datos_despues IS NULL)
    )
);

CREATE INDEX auditoria_registro ON auditoria (tabla, registro_id, fecha);
CREATE INDEX auditoria_usuario ON auditoria (usuario_id, fecha);

-- --- Columnas que esperaban a la tabla usuarios ---------------------------------------------

ALTER TABLE archivos ADD COLUMN subido_por bigint REFERENCES usuarios (id);
ALTER TABLE consultas_pendientes ADD COLUMN asignado_a bigint REFERENCES usuarios (id);

-- --- Rol de base de datos de la aplicación ----------------------------------------------------

-- Rol de grupo, sin inicio de sesión. El usuario con contraseña se crea con
-- `python -m scripts.migrar --crear-usuario-app`, que lee la clave de .env: ninguna
-- contraseña vive en el repositorio. Los roles son del servidor, no de una base, por
-- eso se crea solo si todavía no existe.
DO $rol$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'chatbot_aplicacion') THEN
        CREATE ROLE chatbot_aplicacion NOLOGIN;
    END IF;
END
$rol$;

GRANT USAGE ON SCHEMA public TO chatbot_aplicacion;
-- Leer, agregar y actualizar; nunca crear tablas ni vaciarlas. «No se borra, se desactiva».
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO chatbot_aplicacion;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO chatbot_aplicacion;
-- Excepciones que sí borran: quitar filas de tablas intermedias al editar, cerrar
-- sesiones y eliminar los datos de una persona a su pedido.
GRANT DELETE ON modulos_docentes, pasos_perfiles, requisitos_perfiles, sesiones, interesados
    TO chatbot_aplicacion;
-- La auditoría y el registro de migraciones no se modifican desde la aplicación.
REVOKE UPDATE ON auditoria FROM chatbot_aplicacion;
REVOKE INSERT, UPDATE ON migraciones_aplicadas FROM chatbot_aplicacion;
-- Catálogos que solo cambian con una migración.
REVOKE INSERT, UPDATE ON tipos_programa, perfiles_postulante, roles, permisos_roles
    FROM chatbot_aplicacion;
-- Las tablas de migraciones futuras reciben los mismos permisos básicos.
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE ON TABLES TO chatbot_aplicacion;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT USAGE ON SEQUENCES TO chatbot_aplicacion;
