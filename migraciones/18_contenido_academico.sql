-- 18: los módulos pasan a ser el contenido académico del programa, con un tipo de una
-- lista modificable.
--
-- Decisión de la usuaria del 09/12/2026: una maestría se arma con diplomados, no con
-- módulos. La tabla se llama ahora contenidos_academicos y cada contenido tiene un tipo
-- de un catálogo (módulo, diplomado, trabajo final), al que se pueden agregar tipos sin
-- cambiar el esquema. Los datos y sus vínculos con los docentes se conservan.

CREATE TABLE tipos_contenido_academico (
    codigo text PRIMARY KEY CHECK (codigo ~ '^[a-z_]+$'),
    nombre text NOT NULL CHECK (btrim(nombre) <> '')
);

INSERT INTO tipos_contenido_academico (codigo, nombre)
VALUES ('modulo', 'Módulo'),
       ('diplomado', 'Diplomado'),
       ('trabajo_final', 'Trabajo final');

ALTER TABLE modulos RENAME TO contenidos_academicos;
ALTER SEQUENCE modulos_id_seq RENAME TO contenidos_academicos_id_seq;
ALTER TABLE contenidos_academicos RENAME CONSTRAINT modulos_pkey TO contenidos_academicos_pkey;
ALTER TABLE contenidos_academicos
    RENAME CONSTRAINT modulos_convocatoria_id_fkey TO contenidos_academicos_convocatoria_id_fkey;
ALTER TABLE contenidos_academicos
    RENAME CONSTRAINT modulos_convocatoria_id_orden_key TO contenidos_academicos_convocatoria_id_orden_key;
ALTER TABLE contenidos_academicos
    RENAME CONSTRAINT modulos_descripcion_no_vacia TO contenidos_academicos_descripcion_no_vacia;
ALTER TABLE contenidos_academicos RENAME CONSTRAINT modulos_orden_check TO contenidos_academicos_orden_check;

-- El tipo deja de ser una lista fija en el esquema: lo valida el catálogo.
ALTER TABLE contenidos_academicos DROP CONSTRAINT modulos_tipo_check;
ALTER TABLE contenidos_academicos
    ADD CONSTRAINT contenidos_academicos_tipo_fkey
    FOREIGN KEY (tipo) REFERENCES tipos_contenido_academico (codigo);

ALTER TABLE modulos_docentes RENAME TO contenidos_docentes;
ALTER TABLE contenidos_docentes RENAME COLUMN modulo_id TO contenido_id;
ALTER TABLE contenidos_docentes RENAME CONSTRAINT modulos_docentes_pkey TO contenidos_docentes_pkey;
ALTER TABLE contenidos_docentes
    RENAME CONSTRAINT modulos_docentes_modulo_id_fkey TO contenidos_docentes_contenido_id_fkey;
ALTER TABLE contenidos_docentes
    RENAME CONSTRAINT modulos_docentes_docente_id_fkey TO contenidos_docentes_docente_id_fkey;

COMMENT ON TABLE contenidos_academicos IS
    'Contenido académico de una versión: módulos, diplomados (en una maestría) o trabajo final.';
COMMENT ON COLUMN contenidos_academicos.descripcion IS
    'Opcional. Las preguntas de contenido del chat se responden solo con las descripciones.';

-- El catálogo, como tipos_programa, lo mantiene el dueño del esquema; la aplicación lo lee.
REVOKE INSERT, UPDATE ON tipos_contenido_academico FROM chatbot_aplicacion;
