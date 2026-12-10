-- 15: titulación (guía y contactos), pasos de inscripción por tipo de programa y
-- límite de mensajes por conversación.
--
-- Decisiones de la usuaria del 08/12/2026:
--   · Titulación: el chat entrega la guía «Est. REGULAR - Procedimiento para trámite
--     de titulación AFR» (archivo) y los contactos exclusivos de titulación. No dice
--     en texto los pasos, documentos ni montos (decisión R1 del 03/12).
--   · Pasos de inscripción: cada tipo de programa puede tener sus propios pasos (sin
--     tipo = todos los tipos). Los pasos de titulación vía diplomado (por carrera)
--     solo se agregan en los programas de tipo diplomado.
--   · Una conversación responde hasta 10 mensajes por contexto; después recomienda la
--     atención humana con el contacto que corresponda.
-- Los contactos y el registro del archivo se cargan en local (datos/locales/): la
-- base pública no lleva correos, teléfonos ni la ruta del archivo.

-- --- Contactos institucionales ----------------------------------------------------------

-- Personas de la universidad a las que el chat remite por un tema (hoy, la
-- titulación). Un teléfono fijo con interno se guarda como número + interno.
CREATE TABLE contactos_institucionales (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tema text NOT NULL CHECK (tema IN ('titulacion')),
    nombre text NOT NULL CHECK (btrim(nombre) <> ''),
    cargo text CHECK (btrim(cargo) <> ''),
    correo text CHECK (correo ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
    telefono text CHECK (telefono ~ '^\+[1-9][0-9]{7,14}$'),
    interno text CHECK (interno ~ '^[0-9]{1,6}$'),
    orden integer NOT NULL CHECK (orden > 0),
    vigente boolean NOT NULL DEFAULT true,
    CHECK (interno IS NULL OR telefono IS NOT NULL),
    CHECK (correo IS NOT NULL OR telefono IS NOT NULL)  -- un contacto sin medio no sirve
);

CREATE UNIQUE INDEX contactos_institucionales_orden_vigente
    ON contactos_institucionales (tema, orden)
    WHERE vigente;

-- La aplicación solo los lee: se cargan como configuración.
REVOKE INSERT, UPDATE ON contactos_institucionales FROM chatbot_aplicacion;

-- --- Guía de titulación ----------------------------------------------------------------

ALTER TABLE archivos DROP CONSTRAINT archivos_tipo_check;
ALTER TABLE archivos ADD CONSTRAINT archivos_tipo_check
    CHECK (tipo IN ('brochure', 'guia', 'guia_titulacion', 'plantilla', 'imagen', 'qr_pago'));

-- La guía de titulación es institucional (sin versión) y hay una sola vigente.
ALTER TABLE archivos ADD CONSTRAINT archivos_guia_titulacion_institucional
    CHECK (tipo <> 'guia_titulacion' OR convocatoria_id IS NULL);
CREATE UNIQUE INDEX archivos_guia_titulacion_vigente_unica
    ON archivos (tipo)
    WHERE tipo = 'guia_titulacion' AND vigente;

-- --- Pasos de inscripción por tipo de programa --------------------------------------------

-- Sin tipo: valen para todos los programas. Con tipo: reemplazan a los generales en
-- los programas de ese tipo (gana el más específico, como en los descuentos).
ALTER TABLE pasos_procedimiento
    ADD COLUMN tipo_programa text REFERENCES tipos_programa (codigo);

DROP INDEX pasos_orden_vigente_unico;
CREATE UNIQUE INDEX pasos_orden_vigente_unico
    ON pasos_procedimiento (tipo_programa, orden) NULLS NOT DISTINCT
    WHERE vigente;

-- --- Límite de mensajes por conversación ---------------------------------------------------

-- Mensajes atendidos desde que empezó el contexto actual (se reinicia cuando el
-- contexto vence a las 24 horas, igual que el programa y el perfil).
ALTER TABLE conversaciones
    ADD COLUMN mensajes_en_contexto integer NOT NULL DEFAULT 0
        CHECK (mensajes_en_contexto >= 0);
