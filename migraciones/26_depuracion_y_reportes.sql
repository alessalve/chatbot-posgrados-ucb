-- 26: depuración del chat, vistas de reporte e índices (auditoría del modelo de datos, 10/12/2026).
--
-- - depurar_conversaciones(): la política de retención (30/11/2026) estaba modelada
--   (depurado_en, depurada_en) pero nada la ejecutaba. A los 30 días se borra el texto
--   de los mensajes y se corta todo lo que identifica a la persona: el identificador del
--   canal, el vínculo con interesados y el id del mensaje en WhatsApp. Quedan las
--   métricas anónimas (tema, estado de la respuesta, duración, valoración, programa).
--   La aplicación la llama al arrancar y una vez al día.
-- - reporte_seguimiento: el reporte del panel se calcula al pedirlo, no se guarda.
-- - invitaciones_enviables: lo que se puede enviar ahora (inscripción vigente, grupo
--   activo y consentimiento), comprobado justo antes de enviar.
-- - Índices que faltaban y nombres de restricciones que PostgreSQL había numerado.

-- 1. Conversaciones ------------------------------------------------------------------

ALTER TABLE conversaciones
    DROP CONSTRAINT conversaciones_identificador_externo_check,
    ALTER COLUMN identificador_externo TYPE texto_no_vacio,
    ALTER COLUMN mensajes_en_contexto TYPE smallint,
    -- Una conversación depurada ya no está unida a la persona.
    DROP CONSTRAINT conversaciones_depurada_cerrada,
    ADD CONSTRAINT conversaciones_depurada_cerrada CHECK (
        depurada_en IS NULL
        OR (cerrada_en IS NOT NULL AND identificador_externo IS NULL AND interesado_id IS NULL)),
    -- Si se borra una convocatoria (solo un borrador), la conversación sigue.
    DROP CONSTRAINT conversaciones_convocatoria_id_fkey,
    ADD CONSTRAINT conversaciones_convocatoria_id_fkey
        FOREIGN KEY (convocatoria_id) REFERENCES convocatorias (id) ON DELETE SET NULL;
ALTER TABLE conversaciones RENAME CONSTRAINT conversaciones_check TO conversaciones_pendiente_coherente;
CREATE INDEX conversaciones_por_depurar ON conversaciones (ultimo_mensaje_en) WHERE depurada_en IS NULL;

-- 2. Mensajes ------------------------------------------------------------------------

ALTER TABLE mensajes
    DROP CONSTRAINT mensajes_convocatoria_id_fkey,
    ADD CONSTRAINT mensajes_convocatoria_id_fkey
        FOREIGN KEY (convocatoria_id) REFERENCES convocatorias (id) ON DELETE SET NULL,
    DROP CONSTRAINT mensajes_conversacion_id_fkey,
    ADD CONSTRAINT mensajes_conversacion_id_fkey
        FOREIGN KEY (conversacion_id) REFERENCES conversaciones (id) ON DELETE CASCADE;
ALTER TABLE mensajes RENAME CONSTRAINT mensajes_check TO mensajes_solo_salientes_se_valoran;
ALTER TABLE mensajes RENAME CONSTRAINT mensajes_check1 TO mensajes_comentario_con_valoracion;
CREATE INDEX mensajes_por_depurar ON mensajes (creado_en) WHERE texto IS NOT NULL;

-- 3. Depuración ----------------------------------------------------------------------

-- Se puede llamar las veces que sea: solo toca lo que todavía no se depuró.
CREATE PROCEDURE depurar_conversaciones(plazo interval DEFAULT interval '30 days')
LANGUAGE sql AS $$
    UPDATE mensajes
    SET texto = NULL, comentario_valoracion = NULL, id_externo = NULL, depurado_en = now()
    WHERE texto IS NOT NULL AND creado_en < now() - plazo;

    UPDATE conversaciones
    SET cerrada_en = coalesce(cerrada_en, now()),
        identificador_externo = NULL,
        interesado_id = NULL,
        pendiente = NULL,
        temas_pendientes = '{}',
        texto_pendiente = NULL,
        depurada_en = now()
    WHERE depurada_en IS NULL AND ultimo_mensaje_en < now() - plazo;
$$;
GRANT EXECUTE ON PROCEDURE depurar_conversaciones(interval) TO chatbot_aplicacion;

-- 4. Reporte de seguimiento ----------------------------------------------------------

-- Una fila por persona y convocatoria (interés en la versión actual o inscripción) y
-- una por persona y programa (interés en una versión futura). Parte de intereses E
-- inscripciones: quien se inscribió directamente con el coordinador, sin registrar
-- antes un interés, también aparece. Lleva el id y la revisión de la persona para
-- reimportar la planilla sin pisar datos más recientes.
CREATE VIEW reporte_seguimiento AS
WITH personas AS (
    SELECT interesado_id, convocatoria_id, NULL::bigint AS programa_futuro_id
    FROM intereses WHERE convocatoria_id IS NOT NULL
    UNION
    SELECT interesado_id, convocatoria_id, NULL FROM inscripciones
    UNION
    SELECT interesado_id, NULL, programa_futuro_id
    FROM intereses WHERE programa_futuro_id IS NOT NULL
)
SELECT
    i.id                AS interesado_id,
    i.revision          AS revision_interesado,
    i.nombres,
    i.apellidos,
    i.telefono,
    i.correo,
    i.pais,
    i.departamento_residencia,
    i.lugar_titulacion,
    pr.id               AS programa_id,
    pr.nombre           AS programa,
    c.numero_version,
    CASE WHEN x.convocatoria_id IS NULL THEN 'futura' ELSE 'actual' END AS interes_en,
    pp.nombre           AS perfil,
    it.estado           AS estado_interes,
    CASE WHEN x.convocatoria_id IS NULL THEN 'no_aplica'
         WHEN ins.id IS NULL           THEN 'sin_confirmar'
         WHEN ins.retirada_en IS NULL  THEN 'confirmada'
         ELSE 'retirada'
    END                 AS estado_inscripcion,
    it.creado_en        AS interes_registrado_en,
    ins.confirmado_en
FROM personas x
JOIN interesados i        ON i.id = x.interesado_id
LEFT JOIN convocatorias c ON c.id = x.convocatoria_id
JOIN programas pr         ON pr.id = coalesce(c.programa_id, x.programa_futuro_id)
LEFT JOIN intereses it    ON it.interesado_id = x.interesado_id
                         AND (it.convocatoria_id = x.convocatoria_id
                              OR it.programa_futuro_id = x.programa_futuro_id)
-- Si la persona se retiró y volvió a inscribirse, cuenta la inscripción vigente.
LEFT JOIN LATERAL (
    SELECT s.id, s.perfil_id, s.confirmado_en, s.retirada_en
    FROM inscripciones s
    WHERE s.interesado_id = x.interesado_id AND s.convocatoria_id = x.convocatoria_id
    ORDER BY s.retirada_en IS NULL DESC, s.confirmado_en DESC
    LIMIT 1
) ins ON true
LEFT JOIN perfiles_postulante pp ON pp.id = coalesce(ins.perfil_id, it.perfil_id);

-- 5. Invitaciones que se pueden enviar ahora ----------------------------------------

-- El proceso de envío toma de aquí («UPDATE envios_invitacion SET estado =
-- 'en_proceso' … WHERE id IN (SELECT id FROM invitaciones_enviables)»), así que las
-- condiciones que no pueden ser una FK se comprueban en el momento del envío.
CREATE VIEW invitaciones_enviables AS
SELECT e.id, e.convocatoria_id, e.inscripcion_id, l.url, p.nombres, p.telefono
FROM envios_invitacion e
JOIN inscripciones i            ON i.id = e.inscripcion_id AND i.retirada_en IS NULL
JOIN enlaces l                  ON l.id = e.enlace_id AND l.vigente
JOIN interesados p              ON p.id = i.interesado_id
JOIN consentimientos_contacto k ON k.interesado_id = p.id
                               AND k.finalidad = 'invitacion_grupo'
                               AND k.retirado_en IS NULL
WHERE e.estado = 'pendiente';

GRANT SELECT ON reporte_seguimiento, invitaciones_enviables TO chatbot_aplicacion;

-- 6. Índices que faltaban ------------------------------------------------------------

-- Único sin distinguir mayúsculas ni espacios al borde: «Diplomado en Ciberseguridad»
-- y «diplomado en ciberseguridad » serían, si no, dos programas distintos.
CREATE UNIQUE INDEX programas_nombre_unico ON programas (departamento_id, lower(btrim(nombre)));
-- La PK cubre la búsqueda por contenido; este cubre «¿en qué contenidos enseña X?»
-- y el borrado de un docente.
CREATE INDEX contenidos_docentes_docente ON contenidos_docentes (docente_id);
