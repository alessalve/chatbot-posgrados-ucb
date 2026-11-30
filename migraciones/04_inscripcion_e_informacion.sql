-- 04: organización académica, información para inscribirse y medios de pago comunes.
--
-- Convención de esta migración: en las tablas con convocatoria_id opcional,
-- el valor vacío (NULL) significa «institucional»: vale para todas las convocatorias.

-- --- Organización académica ---------------------------------------------------

CREATE TABLE departamentos (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre text NOT NULL UNIQUE CHECK (btrim(nombre) <> '')
);

-- El director es un contacto para derivar consultas, no un usuario del panel.
-- Su correo y teléfono se cargan desde el panel, nunca en el repositorio.
CREATE TABLE carreras (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    departamento_id bigint NOT NULL REFERENCES departamentos (id),
    nombre text NOT NULL CHECK (btrim(nombre) <> ''),
    director_nombre text,
    director_correo text,
    director_telefono text,
    enlace_agenda_titulacion text CHECK (enlace_agenda_titulacion LIKE 'https://%'),
    UNIQUE (departamento_id, nombre),
    UNIQUE (id, departamento_id)  -- permite exigir que la carrera sea del mismo departamento
);

-- Los tipos dejan de ser un CHECK en programas para compartirlos con reglas_generales.
CREATE TABLE tipos_programa (
    codigo text PRIMARY KEY,
    nombre text NOT NULL
);

INSERT INTO tipos_programa (codigo, nombre)
VALUES
    ('diplomado', 'Diplomado'),
    ('especialidad', 'Especialidad'),
    ('maestria', 'Maestría'),
    ('doctorado', 'Doctorado');

ALTER TABLE programas
    DROP CONSTRAINT programas_tipo_check,
    ADD CONSTRAINT programas_tipo_fkey
        FOREIGN KEY (tipo) REFERENCES tipos_programa (codigo),
    ADD COLUMN departamento_id bigint REFERENCES departamentos (id),
    ADD COLUMN carrera_id bigint,
    ADD CONSTRAINT programas_carrera_del_departamento_fkey
        FOREIGN KEY (carrera_id, departamento_id) REFERENCES carreras (id, departamento_id),
    ADD CONSTRAINT programas_carrera_requiere_departamento
        CHECK (carrera_id IS NULL OR departamento_id IS NOT NULL);

-- --- Perfiles y procedencia ----------------------------------------------------

CREATE TABLE perfiles_postulante (
    codigo text PRIMARY KEY,
    nombre text NOT NULL,
    descripcion text NOT NULL,
    orden smallint NOT NULL UNIQUE CHECK (orden > 0)  -- orden en el menú del chatbot
);

INSERT INTO perfiles_postulante (codigo, nombre, descripcion, orden)
VALUES
    ('titulacion_diplomado', 'Titulación vía diplomado',
     'Estudiante de la UCB que se titula mediante el diplomado.', 1),
    ('alumni', 'Alumni UCB', 'Egresado de la Universidad Católica Boliviana.', 2),
    ('externo', 'Profesional externo', 'Profesional que no es egresado de la UCB.', 3),
    ('corporativo', 'Grupo corporativo',
     'Persona que se inscribe junto con otras de su misma organización.', 4);

-- De dónde salió cada contenido: brochure, proyecto académico, indicaciones de un docente.
CREATE TABLE fuentes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    descripcion text NOT NULL CHECK (btrim(descripcion) <> ''),
    proporcionada_por text,
    recibida_en date NOT NULL
);

ALTER TABLE modulos ADD COLUMN fuente_id bigint REFERENCES fuentes (id);

-- --- Archivos y enlaces ----------------------------------------------------------

-- El archivo se guarda en el almacenamiento del servidor; aquí quedan sus datos.
-- subido_por se agregará con la tabla usuarios.
CREATE TABLE archivos (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    convocatoria_id bigint REFERENCES convocatorias (id),
    tipo text NOT NULL CHECK (tipo IN ('brochure', 'guia', 'plantilla', 'imagen', 'qr_pago')),
    titulo text NOT NULL CHECK (btrim(titulo) <> ''),
    nombre_archivo text NOT NULL CHECK (btrim(nombre_archivo) <> ''),
    tipo_mime text NOT NULL CHECK (tipo_mime IN ('application/pdf', 'image/png', 'image/jpeg')),
    tamano_bytes bigint NOT NULL CHECK (tamano_bytes > 0),
    hash_sha256 char(64) NOT NULL CHECK (hash_sha256 ~ '^[0-9a-f]{64}$'),
    ruta_almacenamiento text NOT NULL UNIQUE,
    vigente boolean NOT NULL DEFAULT true,
    subido_en timestamptz NOT NULL DEFAULT now(),
    UNIQUE NULLS NOT DISTINCT (convocatoria_id, hash_sha256)  -- el mismo archivo no se sube dos veces
);

-- Los enlaces de grupos de WhatsApp nunca se entregan por una consulta pública:
-- solo salen como invitación a destinatarios confirmados.
CREATE TABLE enlaces (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    convocatoria_id bigint REFERENCES convocatorias (id),
    tipo text NOT NULL CHECK (
        tipo IN ('formulario_inscripcion', 'grupo_estudiantes', 'grupo_docentes')
    ),
    url text NOT NULL CHECK (url LIKE 'https://%'),
    descripcion text,
    vigente boolean NOT NULL DEFAULT true,
    CHECK (tipo = 'formulario_inscripcion' OR convocatoria_id IS NOT NULL)
);

-- Un solo enlace vigente por tipo, sea institucional o de una convocatoria.
CREATE UNIQUE INDEX enlaces_vigente_unico
    ON enlaces (convocatoria_id, tipo) NULLS NOT DISTINCT
    WHERE vigente;

-- El enlace alternativo nunca se usó; su lugar ahora es la tabla enlaces.
ALTER TABLE convocatorias DROP COLUMN enlace_inscripcion_alternativo;

-- --- Procedimiento de inscripción ------------------------------------------------

-- Una sola lista ordenada por convocatoria. Un paso sin filas en pasos_perfiles
-- aplica a todos los perfiles. La instrucción puede incluir marcadores que Python
-- completa con datos de otras tablas, para no repetir importes ni enlaces:
--   {formulario} {agenda} {director} {carrera} {planes}
CREATE TABLE pasos_procedimiento (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    convocatoria_id bigint NOT NULL REFERENCES convocatorias (id),
    orden integer NOT NULL CHECK (orden > 0),
    instruccion text NOT NULL CHECK (btrim(instruccion) <> ''),
    fuente_id bigint REFERENCES fuentes (id),
    vigente boolean NOT NULL DEFAULT true,
    CONSTRAINT pasos_marcadores_conocidos CHECK (
        instruccion !~ '\{(?!(formulario|agenda|director|carrera|planes)\})'
    )
);

CREATE UNIQUE INDEX pasos_orden_vigente_unico
    ON pasos_procedimiento (convocatoria_id, orden)
    WHERE vigente;

CREATE TABLE pasos_perfiles (
    paso_id bigint NOT NULL REFERENCES pasos_procedimiento (id) ON DELETE CASCADE,
    perfil text NOT NULL REFERENCES perfiles_postulante (codigo),
    PRIMARY KEY (paso_id, perfil)
);

-- Sin orden: lo que importa es si el documento es indispensable para aceptar la
-- inscripción o si puede entregarse después (sigue siendo obligatorio).
CREATE TABLE requisitos_documentos (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    convocatoria_id bigint NOT NULL REFERENCES convocatorias (id),
    documento text NOT NULL CHECK (btrim(documento) <> ''),
    detalle text,
    prioridad text NOT NULL CHECK (prioridad IN ('indispensable', 'con_tolerancia')),
    plazo_entrega text,
    archivo_id bigint REFERENCES archivos (id),  -- plantilla descargable, si existe
    fuente_id bigint REFERENCES fuentes (id),
    vigente boolean NOT NULL DEFAULT true,
    CHECK (prioridad = 'con_tolerancia' OR plazo_entrega IS NULL)
);

CREATE UNIQUE INDEX requisitos_documento_vigente_unico
    ON requisitos_documentos (convocatoria_id, documento)
    WHERE vigente;

CREATE TABLE requisitos_perfiles (
    requisito_id bigint NOT NULL REFERENCES requisitos_documentos (id) ON DELETE CASCADE,
    perfil text NOT NULL REFERENCES perfiles_postulante (codigo),
    PRIMARY KEY (requisito_id, perfil)
);

-- Indicaciones que valen para un tipo de programa; sin tipo, para todos.
CREATE TABLE reglas_generales (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tipo_programa text REFERENCES tipos_programa (codigo),
    tema text NOT NULL CHECK (btrim(tema) <> ''),
    texto text NOT NULL CHECK (btrim(texto) <> ''),
    fuente_id bigint REFERENCES fuentes (id),
    vigente boolean NOT NULL DEFAULT true
);

-- --- Medios de pago institucionales ----------------------------------------------

-- La cuenta bancaria y el QR son comunes a todos los programas: convocatoria_id
-- pasa a ser opcional. El QR deja de ser un texto y apunta a su imagen en archivos.
ALTER TABLE medios_pago
    ALTER COLUMN convocatoria_id DROP NOT NULL,
    ADD COLUMN archivo_id bigint REFERENCES archivos (id),
    DROP CONSTRAINT medios_pago_check1;

ALTER TABLE medios_pago
    DROP COLUMN referencia_qr,
    ADD CONSTRAINT medios_pago_datos_por_tipo CHECK (
        (
            tipo = 'cuenta_bancaria'
            AND banco IS NOT NULL
            AND tipo_cuenta IS NOT NULL
            AND numero_cuenta IS NOT NULL
            AND titular IS NOT NULL
            AND (permite_deposito OR permite_transferencia)
            AND archivo_id IS NULL
        )
        OR
        (
            tipo = 'qr'
            AND archivo_id IS NOT NULL
            AND banco IS NULL
            AND tipo_cuenta IS NULL
            AND numero_cuenta IS NULL
            AND titular IS NULL
            AND nit IS NULL
            AND NOT permite_deposito
            AND NOT permite_transferencia
        )
    );
