-- 11: derivación de consultas y registro de interesados desde el chat.
--
-- «datos_contacto»: el chatbot pidió nombre y celular para que el coordinador
-- responda una consulta derivada o avise sobre un programa. Mientras espera, la
-- conversación guarda en temas_pendientes la intención (derivacion, interes_actual
-- o interes_futuro).
-- «derivada»: la respuesta del chatbot registró una consulta para una persona.

ALTER TABLE conversaciones
    DROP CONSTRAINT conversaciones_pendiente_check,
    ADD CONSTRAINT conversaciones_pendiente_check
        CHECK (pendiente IN ('convocatoria', 'perfil', 'datos_contacto'));

ALTER TABLE mensajes
    DROP CONSTRAINT mensajes_estado_respuesta_check,
    ADD CONSTRAINT mensajes_estado_respuesta_check CHECK (
        estado_respuesta IN (
            'respondida',
            'informacion_insuficiente',
            'plan_no_encontrado',
            'convocatoria_no_disponible',
            'aclaracion_requerida',
            'derivada'
        )
    );
