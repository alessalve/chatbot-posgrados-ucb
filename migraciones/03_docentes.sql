CREATE TABLE docentes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre_completo text NOT NULL CHECK (btrim(nombre_completo) <> ''),
    grado_academico text
);

CREATE TABLE modulos_docentes (
    modulo_id bigint NOT NULL REFERENCES modulos (id),
    docente_id bigint NOT NULL REFERENCES docentes (id),
    PRIMARY KEY (modulo_id, docente_id)
);