-- 05: conversaciones y mensajes para conservar el contexto, medir tiempos y
-- registrar la valoración de las respuestas durante las pruebas.

-- Una convocatoria nueva queda con inscripciones abiertas, salvo que el personal
-- cargue la información por adelantado y la marque como programada.
ALTER TABLE convocatorias ALTER COLUMN estado_oferta SET DEFAULT 'inscripciones_abiertas';

CREATE TABLE conversaciones (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    canal text NOT NULL CHECK (canal IN ('web', 'whatsapp')),
    -- Sesión del navegador o número de WhatsApp.
    identificador_externo text NOT NULL CHECK (btrim(identificador_externo) <> ''),
    convocatoria_id bigint REFERENCES convocatorias (id),
    perfil text REFERENCES perfiles_postulante (codigo),
    -- Qué pregunta del chatbot espera respuesta. Mientras tanto se guarda la
    -- consulta original (texto y temas) para responderla al recibir la respuesta.
    pendiente text CHECK (pendiente IN ('convocatoria', 'perfil')),
    temas_pendientes text[] NOT NULL DEFAULT '{}',
    texto_pendiente text,
    iniciada_en timestamptz NOT NULL DEFAULT now(),
    ultimo_mensaje_en timestamptz NOT NULL DEFAULT now(),
    cerrada_en timestamptz,
    CHECK (
        pendiente IS NOT NULL
        OR (cardinality(temas_pendientes) = 0 AND texto_pendiente IS NULL)
    )
);

-- Una sola conversación abierta por persona y canal.
CREATE UNIQUE INDEX conversaciones_abierta_unica
    ON conversaciones (canal, identificador_externo)
    WHERE cerrada_en IS NULL;

CREATE TABLE mensajes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversacion_id bigint NOT NULL REFERENCES conversaciones (id),
    direccion text NOT NULL CHECK (direccion IN ('entrante', 'saliente')),
    texto text NOT NULL,
    convocatoria_id bigint REFERENCES convocatorias (id),
    temas text[] NOT NULL DEFAULT '{}',
    estado_respuesta text CHECK (
        estado_respuesta IN (
            'respondida',
            'informacion_insuficiente',
            'plan_no_encontrado',
            'convocatoria_no_disponible',
            'aclaracion_requerida'
        )
    ),
    duracion_ms integer CHECK (duracion_ms >= 0),
    -- Id del mensaje en Meta: evita procesar dos veces un reintento del webhook.
    id_externo text UNIQUE,
    -- Valoración de quien prueba el chatbot.
    valoracion text CHECK (valoracion IN ('correcta', 'incorrecta')),
    comentario_valoracion text,
    creado_en timestamptz NOT NULL DEFAULT now(),
    CHECK (direccion = 'saliente' OR (estado_respuesta IS NULL AND valoracion IS NULL)),
    CHECK (valoracion IS NOT NULL OR comentario_valoracion IS NULL)
);

CREATE INDEX mensajes_conversacion ON mensajes (conversacion_id, creado_en);
