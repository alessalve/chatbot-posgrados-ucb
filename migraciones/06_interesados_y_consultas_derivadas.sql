-- 06: publicación de convocatorias, interesados y consultas derivadas a una persona.
--
-- Correcciones del análisis del 30/11/2026 incorporadas aquí:
--   1  estado «borrador»: lo que se está cargando no se muestra al público
--   3  el perfil depende del interés en un programa, no de la persona
--   4  registrar los datos que la persona entrega, con cuándo y por qué canal
--   5  todo programa pertenece a un departamento (los permisos son por departamento)
--   6  un interés solo puede apuntar a una convocatoria de su mismo programa
--   7  la consulta derivada guarda el mensaje que la originó
--   14 concurrencia optimista en convocatorias
--   y la retención: texto e identificador pueden depurarse sin borrar las métricas.

-- --- Programas y convocatorias --------------------------------------------------

ALTER TABLE programas
    ALTER COLUMN departamento_id SET NOT NULL,
    -- Con el departamento obligatorio, esta regla ya no hace falta.
    DROP CONSTRAINT programas_carrera_requiere_departamento;

-- «borrador»: versión en preparación desde el panel; el chatbot no la ofrece hasta
-- que se publica (pasa a programada o inscripciones_abiertas).
ALTER TABLE convocatorias
    DROP CONSTRAINT convocatorias_estado_oferta_check,
    ADD CONSTRAINT convocatorias_estado_oferta_check CHECK (
        estado_oferta IN (
            'borrador',
            'programada',
            'inscripciones_abiertas',
            'inscripciones_cerradas',
            'en_curso',
            'finalizada',
            'cancelada'
        )
    ),
    -- Sube con cada cambio desde el panel: si dos personas editan la misma versión,
    -- la segunda recibe un conflicto en lugar de pisar el cambio de la primera.
    ADD COLUMN version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    -- Versión de la que se copió el contenido al duplicar un programa o convocatoria.
    ADD COLUMN copiada_de_id bigint REFERENCES convocatorias (id),
    ADD CONSTRAINT convocatorias_no_se_copia_de_si_misma CHECK (copiada_de_id <> id),
    -- Permite exigir que una convocatoria referida sea del programa indicado.
    ADD CONSTRAINT convocatorias_id_programa_unico UNIQUE (id, programa_id);

ALTER TABLE planes_pago
    ADD CONSTRAINT planes_pago_moneda_iso CHECK (moneda ~ '^[A-Z]{3}$');

-- --- Interesados -------------------------------------------------------------------

-- Persona que dejó sus datos para que el coordinador la contacte. No hay una
-- pregunta de consentimiento aparte: entregar los datos cuando el chatbot los pide,
-- explicando para qué, es la aceptación. Se guarda cuándo y por qué canal.
-- Los datos personales nunca se cargan desde el repositorio (datos/).
CREATE TABLE interesados (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombres text NOT NULL CHECK (btrim(nombres) <> ''),
    apellidos text,
    -- Formato internacional: +591 seguido del número, sin espacios.
    telefono text NOT NULL UNIQUE CHECK (telefono ~ '^\+[1-9][0-9]{7,14}$'),
    pais text,
    condicion text CHECK (condicion IN ('estudiante', 'titulado')),
    lugar_titulacion text,
    canal_origen text NOT NULL CHECK (canal_origen IN ('web', 'whatsapp', 'panel', 'planilla')),
    datos_entregados_en timestamptz NOT NULL DEFAULT now(),
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0)
);

-- Interés de una persona en un programa: en su convocatoria actual o en una futura.
-- El perfil va aquí porque depende de la inscripción: alguien puede ser alumni en un
-- programa y entrar con su empresa en otro.
CREATE TABLE intereses (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- Si se borran los datos de una persona a su pedido, se borran sus intereses.
    interesado_id bigint NOT NULL REFERENCES interesados (id) ON DELETE CASCADE,
    programa_id bigint NOT NULL REFERENCES programas (id),
    convocatoria_id bigint,
    perfil text REFERENCES perfiles_postulante (codigo),
    momento text NOT NULL CHECK (momento IN ('actual', 'futura')),
    estado text NOT NULL DEFAULT 'nuevo'
        CHECK (estado IN ('nuevo', 'contactado', 'inscrito', 'descartado')),
    notas text,
    creado_en timestamptz NOT NULL DEFAULT now(),
    actualizado_en timestamptz NOT NULL DEFAULT now(),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    -- La convocatoria debe ser del mismo programa.
    CONSTRAINT intereses_convocatoria_del_programa_fkey
        FOREIGN KEY (convocatoria_id, programa_id) REFERENCES convocatorias (id, programa_id),
    -- El interés en la oferta actual dice en qué convocatoria; el futuro, no.
    CONSTRAINT intereses_actual_con_convocatoria
        CHECK (momento = 'futura' OR convocatoria_id IS NOT NULL)
);

-- Un solo interés abierto por persona y programa.
CREATE UNIQUE INDEX intereses_abierto_unico
    ON intereses (interesado_id, programa_id)
    WHERE estado IN ('nuevo', 'contactado');
CREATE INDEX intereses_programa_estado ON intereses (programa_id, estado);

-- --- Conversaciones: identificación y retención --------------------------------------

-- Retención: el contexto se cierra tras 24 h sin mensajes; el texto y el identificador
-- se depuran después (scripts/depurar.py). Las métricas quedan, ya anónimas.
ALTER TABLE conversaciones
    ADD COLUMN interesado_id bigint REFERENCES interesados (id) ON DELETE SET NULL,
    ADD COLUMN depurada_en timestamptz,
    ALTER COLUMN identificador_externo DROP NOT NULL,
    -- Una conversación abierta siempre sabe con quién habla.
    ADD CONSTRAINT conversaciones_abierta_identificada
        CHECK (cerrada_en IS NOT NULL OR identificador_externo IS NOT NULL),
    ADD CONSTRAINT conversaciones_depurada_cerrada
        CHECK (depurada_en IS NULL OR (cerrada_en IS NOT NULL AND identificador_externo IS NULL));

CREATE INDEX conversaciones_interesado ON conversaciones (interesado_id) WHERE interesado_id IS NOT NULL;

ALTER TABLE mensajes
    ADD COLUMN depurado_en timestamptz,
    ALTER COLUMN texto DROP NOT NULL,
    ADD CONSTRAINT mensajes_texto_o_depurado CHECK ((texto IS NULL) = (depurado_en IS NOT NULL));

-- --- Consultas derivadas a una persona ----------------------------------------------

-- motivo:
--   fuera_de_limite  el chatbot no está autorizado a responderla (criterio académico,
--                    información administrativa especializada): límite 1.5 del informe
--   atencion_humana  la persona pidió hablar con alguien
-- area: a quién le toca (responsable académico o coordinación).
-- asignado_a se agrega con la tabla usuarios (migración 08).
CREATE TABLE consultas_pendientes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversacion_id bigint NOT NULL REFERENCES conversaciones (id),
    mensaje_id bigint REFERENCES mensajes (id),
    interesado_id bigint REFERENCES interesados (id) ON DELETE SET NULL,
    convocatoria_id bigint REFERENCES convocatorias (id),
    pregunta text,
    -- Programa, perfil y temas del momento: su forma varía por conversación.
    contexto jsonb,
    motivo text NOT NULL CHECK (motivo IN ('fuera_de_limite', 'atencion_humana')),
    area text NOT NULL CHECK (area IN ('academica', 'administrativa', 'general')),
    estado text NOT NULL DEFAULT 'abierta'
        CHECK (estado IN ('abierta', 'en_atencion', 'resuelta', 'descartada')),
    respuesta text,
    creada_en timestamptz NOT NULL DEFAULT now(),
    resuelta_en timestamptz,
    depurada_en timestamptz,
    -- Cerrada (resuelta o descartada) si y solo si tiene fecha de cierre.
    CONSTRAINT consultas_cierre_coherente
        CHECK ((estado IN ('resuelta', 'descartada')) = (resuelta_en IS NOT NULL)),
    CONSTRAINT consultas_pregunta_o_depurada
        CHECK ((pregunta IS NULL) = (depurada_en IS NOT NULL)),
    -- Solo se depura lo que ya se cerró.
    CONSTRAINT consultas_depurada_cerrada
        CHECK (depurada_en IS NULL OR resuelta_en IS NOT NULL)
);

CREATE INDEX consultas_pendientes_abiertas
    ON consultas_pendientes (area, creada_en)
    WHERE estado IN ('abierta', 'en_atencion');
