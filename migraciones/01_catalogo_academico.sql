CREATE TABLE programas (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre text NOT NULL,
    tipo text NOT NULL CHECK (
        tipo IN ('diplomado', 'maestria', 'doctorado', 'especialidad')
    ),
    area text,
    sede text
);

CREATE TABLE convocatorias (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    programa_id bigint NOT NULL REFERENCES programas (id),
    numero_version integer NOT NULL CHECK (numero_version > 0),
    resumen text,
    publico_objetivo text,
    aprendizajes text,
    modalidad text,
    descripcion_modalidad text,
    duracion_meses integer CHECK (duracion_meses > 0),
    fecha_inicio_programada date,
    fecha_fin_programada date,
    horario_general text,
    enlace_inscripcion_alternativo text,
    estado_oferta text NOT NULL CHECK (
        estado_oferta IN (
            'programada',
            'inscripciones_abiertas',
            'inscripciones_cerradas',
            'en_curso',
            'finalizada',
            'cancelada'
        )
    ),
    UNIQUE (programa_id, numero_version),
    CHECK (fecha_fin_programada >= fecha_inicio_programada)
);

CREATE TABLE modulos (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    convocatoria_id bigint NOT NULL REFERENCES convocatorias (id),
    orden integer NOT NULL CHECK (orden > 0),
    nombre text NOT NULL,
    tipo text NOT NULL CHECK (tipo IN ('modulo', 'trabajo_final')),
    descripcion text,
    fecha_inicio_programada date,
    fecha_fin_programada date,
    fechas_clase_programadas date[] NOT NULL DEFAULT '{}',
    UNIQUE (convocatoria_id, orden),
    CHECK (fecha_fin_programada >= fecha_inicio_programada)
);
