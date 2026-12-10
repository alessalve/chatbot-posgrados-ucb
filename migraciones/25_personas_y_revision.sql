-- 25: personas, consentimiento, envíos y revisión (auditoría del modelo de datos, 10/12/2026).
--
-- - revision reemplaza a version en convocatorias, interesados e intereses: las tres
--   tablas que más de una persona edita desde el panel. Es el control de edición
--   simultánea: el panel guarda con «WHERE id = … AND revision = …»; si otra persona
--   guardó antes, no se actualiza ninguna fila y el panel avisa. También la usa la
--   reimportación de planillas: la planilla exportada lleva id y revisión, y una
--   planilla vieja no pisa datos más recientes. Un disparador la incrementa, así que
--   el código no puede olvidarlo; otro mantiene actualizado_en.
--   En inscripciones y usuarios se quita (cada fila la edita una sola persona).
-- - interesados: + correo y departamento de residencia; - condicion (el chat nunca la
--   llenaba) y datos_entregados_en (era igual a creado_en).
-- - consentimientos_contacto (nueva): para qué aceptó la persona que la contacten.
--   WhatsApp exige que la persona haya aceptado antes de que la institución le
--   escriba por iniciativa propia, que es justamente el envío del enlace del grupo.
-- - intereses: guarda UNA de dos cosas, la convocatoria (interés en la versión actual)
--   o el programa (interés en una versión futura que todavía no existe). Antes
--   guardaba programa y convocatoria a la vez, más «momento», que era deducible.
--   Se quita el estado «inscrito»: eso ya lo dice inscripciones.
-- - envios_invitacion: dos FK compuestas reemplazan al disparador de validación (la
--   inscripción y el grupo son de la misma convocatoria). Estados nuevos: en_proceso
--   (evita que dos procesos manden el mismo mensaje) y cancelado. Se quitan
--   solicitado_por (auditoría) y plantilla_meta (configuración de la aplicación).
-- - convocatorias: el estado inicial pasa a «borrador» (una convocatoria recién creada
--   e incompleta no debe verse en el chat) y se quita copiada_de_id (duplicar es una
--   acción del panel; no hace falta guardar de cuál se copió).

-- 1. Funciones para los disparadores -------------------------------------------------

CREATE FUNCTION marcar_actualizacion() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.actualizado_en := now();
    RETURN NEW;
END
$$;

CREATE FUNCTION incrementar_revision() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.revision := OLD.revision + 1;
    RETURN NEW;
END
$$;

-- 2. Convocatorias -------------------------------------------------------------------

ALTER TABLE intereses DROP CONSTRAINT intereses_convocatoria_del_programa_fkey;  -- se rehace en 5
ALTER TABLE convocatorias
    DROP CONSTRAINT convocatorias_id_programa_unico,  -- solo la usaba esa FK
    DROP COLUMN copiada_de_id,
    ALTER COLUMN estado_oferta SET DEFAULT 'borrador';
ALTER TABLE convocatorias RENAME COLUMN version TO revision;
ALTER TABLE convocatorias RENAME CONSTRAINT convocatorias_version_check TO convocatorias_revision_check;
CREATE TRIGGER convocatorias_revision
    BEFORE UPDATE ON convocatorias FOR EACH ROW EXECUTE FUNCTION incrementar_revision();

-- 3. Interesados ---------------------------------------------------------------------

ALTER TABLE interesados
    DROP COLUMN condicion,
    DROP COLUMN datos_entregados_en,
    DROP CONSTRAINT interesados_nombres_check,
    DROP CONSTRAINT interesados_telefono_check,
    ALTER COLUMN nombres TYPE texto_no_vacio,
    ALTER COLUMN apellidos TYPE texto_no_vacio,
    ALTER COLUMN telefono TYPE telefono_e164,
    ALTER COLUMN pais TYPE texto_no_vacio,
    ALTER COLUMN lugar_titulacion TYPE texto_no_vacio,
    ADD COLUMN correo correo_electronico,
    -- La Paz, Santa Cruz… (no es el departamento académico).
    ADD COLUMN departamento_residencia texto_no_vacio;
ALTER TABLE interesados RENAME COLUMN version TO revision;
ALTER TABLE interesados RENAME CONSTRAINT interesados_version_check TO interesados_revision_check;
CREATE TRIGGER interesados_actualizado_en
    BEFORE UPDATE ON interesados FOR EACH ROW EXECUTE FUNCTION marcar_actualizacion();
CREATE TRIGGER interesados_revision
    BEFORE UPDATE ON interesados FOR EACH ROW EXECUTE FUNCTION incrementar_revision();

-- 4. Consentimiento de contacto ------------------------------------------------------

-- Una fila por persona y finalidad. Retirar el consentimiento llena retirado_en;
-- volver a darlo actualiza otorgado_en y vacía retirado_en. No se guarda el historial
-- de cambios (no hay auditoría).
CREATE TABLE consentimientos_contacto (
    interesado_id  bigint      NOT NULL REFERENCES interesados (id) ON DELETE CASCADE,
    finalidad      text        NOT NULL CHECK (finalidad IN ('seguimiento', 'invitacion_grupo')),
    origen         text        NOT NULL CHECK (origen IN ('chat', 'panel', 'planilla')),
    otorgado_en    timestamptz NOT NULL DEFAULT now(),
    retirado_en    timestamptz,
    PRIMARY KEY (interesado_id, finalidad),
    CONSTRAINT consentimientos_retiro_posterior CHECK (retirado_en >= otorgado_en)
);
-- Quien ya dejó sus datos en el chat aceptó que lo registren para darle seguimiento
-- (decisión del 30/11/2026: entregar los datos es la aceptación).
INSERT INTO consentimientos_contacto (interesado_id, finalidad, origen, otorgado_en)
SELECT id, 'seguimiento', 'chat', creado_en FROM interesados WHERE canal_origen IN ('web', 'whatsapp');

-- 5. Intereses: actual (convocatoria) o futuro (programa) ----------------------------

UPDATE intereses SET estado = 'contactado' WHERE estado = 'inscrito';  -- lo dice inscripciones
ALTER TABLE intereses ADD COLUMN programa_futuro_id bigint REFERENCES programas (id);
UPDATE intereses SET programa_futuro_id = programa_id, convocatoria_id = NULL WHERE momento = 'futura';
ALTER TABLE intereses
    DROP CONSTRAINT intereses_estado_check,
    DROP COLUMN momento,     -- elimina también intereses_actual_con_convocatoria
    DROP COLUMN programa_id, -- elimina también intereses_abierto_unico e intereses_programa_estado
    ADD CONSTRAINT intereses_estado_check CHECK (estado IN ('nuevo', 'contactado', 'descartado')),
    ADD CONSTRAINT intereses_convocatoria_id_fkey FOREIGN KEY (convocatoria_id) REFERENCES convocatorias (id),
    ALTER COLUMN notas TYPE texto_no_vacio,
    ADD CONSTRAINT intereses_actual_o_futuro CHECK (num_nonnulls(convocatoria_id, programa_futuro_id) = 1);
ALTER TABLE intereses RENAME COLUMN version TO revision;
ALTER TABLE intereses RENAME CONSTRAINT intereses_version_check TO intereses_revision_check;
-- Un interés por persona y convocatoria, y uno por persona y programa futuro. Si
-- alguien descartado vuelve a interesarse, se reactiva la misma fila. Empiezan por la
-- convocatoria o el programa: sirven también para el listado del panel.
CREATE UNIQUE INDEX intereses_por_convocatoria
    ON intereses (convocatoria_id, interesado_id) WHERE convocatoria_id IS NOT NULL;
CREATE UNIQUE INDEX intereses_por_programa_futuro
    ON intereses (programa_futuro_id, interesado_id) WHERE programa_futuro_id IS NOT NULL;
CREATE INDEX intereses_interesado ON intereses (interesado_id);
CREATE TRIGGER intereses_actualizado_en
    BEFORE UPDATE ON intereses FOR EACH ROW EXECUTE FUNCTION marcar_actualizacion();
CREATE TRIGGER intereses_revision
    BEFORE UPDATE ON intereses FOR EACH ROW EXECUTE FUNCTION incrementar_revision();

-- 6. Inscripciones -------------------------------------------------------------------

DROP INDEX inscripciones_vigente_unica;
DROP INDEX inscripciones_convocatoria;
ALTER TABLE inscripciones
    DROP COLUMN version,
    ADD CONSTRAINT inscripciones_retiro_posterior CHECK (retirada_en >= confirmado_en),
    -- Superclave para la FK compuesta de envios_invitacion.
    ADD CONSTRAINT inscripciones_id_convocatoria UNIQUE (id, convocatoria_id);
CREATE UNIQUE INDEX inscripciones_vigente_unica
    ON inscripciones (convocatoria_id, interesado_id) WHERE retirada_en IS NULL;
CREATE INDEX inscripciones_interesado ON inscripciones (interesado_id);

-- 7. Envíos de la invitación al grupo ------------------------------------------------

DO $verificar$
BEGIN
    IF EXISTS (SELECT 1 FROM envios_invitacion) THEN
        RAISE EXCEPTION 'La migración 25 supone que todavía no hay envíos de invitaciones.';
    END IF;
END
$verificar$;
DROP TABLE envios_invitacion;
DROP FUNCTION validar_envio_invitacion();

-- Superclave para la FK compuesta: como solo el grupo de estudiantes tiene
-- convocatoria, casar (enlace, convocatoria) garantiza a la vez el tipo de enlace y
-- que sea el grupo de esa convocatoria.
ALTER TABLE enlaces ADD CONSTRAINT enlaces_id_convocatoria UNIQUE (id, convocatoria_id);

-- Que la inscripción siga vigente, el enlace activo y que haya consentimiento no puede
-- ser una FK: se comprueba justo antes de enviar (vista invitaciones_enviables, 26).
CREATE TABLE envios_invitacion (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    convocatoria_id  bigint      NOT NULL,
    inscripcion_id   bigint      NOT NULL,
    enlace_id        bigint      NOT NULL,
    estado           text        NOT NULL DEFAULT 'pendiente' CHECK (estado IN (
                                     'pendiente', 'en_proceso', 'enviado', 'fallido', 'cancelado')),
    id_mensaje_meta  text UNIQUE,
    detalle_error    texto_no_vacio,
    solicitado_en    timestamptz NOT NULL DEFAULT now(),
    enviado_en       timestamptz,
    CONSTRAINT envios_inscripcion_de_la_convocatoria
        FOREIGN KEY (inscripcion_id, convocatoria_id)
        REFERENCES inscripciones (id, convocatoria_id) ON DELETE CASCADE,
    CONSTRAINT envios_grupo_de_la_convocatoria
        FOREIGN KEY (enlace_id, convocatoria_id) REFERENCES enlaces (id, convocatoria_id),
    CONSTRAINT envios_enviado_con_fecha_e_id
        CHECK ((estado = 'enviado') = (enviado_en IS NOT NULL AND id_mensaje_meta IS NOT NULL)),
    CONSTRAINT envios_fallido_con_detalle
        CHECK (estado <> 'fallido' OR detalle_error IS NOT NULL)
);
-- No se envía dos veces el mismo grupo a la misma inscripción, salvo un reintento
-- después de un fallo o de una cancelación.
CREATE UNIQUE INDEX envios_inscripcion_unico
    ON envios_invitacion (enlace_id, inscripcion_id) WHERE estado NOT IN ('fallido', 'cancelado');
CREATE INDEX envios_inscripcion ON envios_invitacion (inscripcion_id);
CREATE INDEX envios_pendientes ON envios_invitacion (solicitado_en) WHERE estado = 'pendiente';

-- 8. Privilegios ---------------------------------------------------------------------

-- Los mismos privilegios básicos que las demás tablas (migración 08), escritos aquí
-- para que se lean junto a las tablas nuevas.
GRANT SELECT, INSERT, UPDATE ON envios_invitacion, consentimientos_contacto TO chatbot_aplicacion;
