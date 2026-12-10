-- 24: configuración institucional simplificada (auditoría del modelo de datos, 10/12/2026).
--
-- - descuentos: de 12 columnas a 5 (nombre, porcentaje, descripción y perfil). El chat
--   no calcula montos, así que es_grupal, minimo_personas, acumulable_con_contado y
--   por_pago_al_contado solo servían para armar el texto: ese texto pasa a la
--   descripción, tal como se publica. Valen para todos los programas (se quitan
--   convocatoria_id y tipo_programa_id, que ninguna fila usaba). Sin perfil = vale para
--   todos: es el del pago al contado.
-- - medios_pago: los medios son institucionales (sin convocatoria_id). «Está activo» se
--   decía de tres formas (habilitado, vigente_desde y vigente_hasta); queda una:
--   habilitado. Toda cuenta admite depósito y transferencia. Un QR solo puede apuntar a
--   un archivo de tipo QR de pago.
-- - planes_pago: un plan por convocatoria, así que la clave es convocatoria_id.
--   Pago inicial, cuotas y monto de cuota pasan a ser opcionales en grupo: un programa
--   que publica solo el precio total ya se puede registrar. Si hay cuotas, el total
--   debe cuadrar.
-- - sede: pasa de programas a convocatorias. Cada versión se dicta en una sede; dos
--   versiones del mismo programa pueden dictarse en sedes distintas.
-- - archivos: se quita subido_por (era auditoría, que se decidió no tener). Los tipos se
--   ajustan a lo que se guarda: «guia» pasa a «documento_informativo» e «imagen» a
--   «afiche».
-- - pasos_procedimiento pasa a llamarse pasos_inscripcion, y requisitos_documentos,
--   requisitos_inscripcion: se gestionan juntos en el panel, pero son cosas distintas
--   (un paso es una acción ordenada; un requisito, un documento). Se conserva el plazo
--   de entrega, que el chat muestra.
-- - Se quita «vigente» de pasos, requisitos, pasos de titulación, contactos y
--   descuentos: nadie referencia esas filas, así que lo que ya no rige se borra. Se
--   conserva en archivos y enlaces, porque otras tablas guardan cuál se usó.
-- - contactos_institucionales: se quitan el interno telefónico (decisión 4: es un dato
--   de uso administrativo entre trabajadores de la universidad, no para el público) y
--   el orden (se listan en el orden en que se registraron).

-- 1. Dominios ------------------------------------------------------------------------

CREATE DOMAIN porcentaje AS numeric(5,2) CHECK (VALUE > 0 AND VALUE <= 100);
-- numeric acepta 'NaN', y en PostgreSQL 'NaN' >= 0 es verdadero: un CHECK (monto >= 0)
-- no lo detiene. El dominio lo excluye de forma explícita.
CREATE DOMAIN monto AS numeric(12,2) CHECK (VALUE >= 0 AND VALUE <> 'NaN');

-- 2. Descuentos ----------------------------------------------------------------------

DELETE FROM descuentos WHERE NOT vigente;
DO $verificar$
BEGIN
    IF EXISTS (SELECT 1 FROM descuentos WHERE convocatoria_id IS NOT NULL OR tipo_programa_id IS NOT NULL) THEN
        RAISE EXCEPTION 'Hay descuentos propios de una convocatoria o de un tipo de programa.';
    END IF;
END
$verificar$;

ALTER TABLE descuentos RENAME COLUMN tipo_descuento TO nombre;
ALTER TABLE descuentos ADD COLUMN descripcion texto_no_vacio;
-- El texto que antes armaba el chat queda escrito en la descripción.
UPDATE descuentos
SET descripcion = nullif(concat_ws(' ',
        CASE WHEN es_grupal THEN format('Para grupos de al menos %s personas.', minimo_personas) END,
        nullif(btrim(condiciones), ''),
        CASE WHEN acumulable_con_contado THEN 'Se puede sumar al descuento del pago al contado.' END
    ), '');
ALTER TABLE descuentos
    DROP COLUMN es_grupal,
    DROP COLUMN minimo_personas,
    DROP COLUMN condiciones,
    DROP COLUMN acumulable_con_contado,
    DROP COLUMN por_pago_al_contado,
    DROP COLUMN convocatoria_id,
    DROP COLUMN tipo_programa_id,
    DROP COLUMN vigente,
    DROP CONSTRAINT descuentos_tipo_descuento_check,
    DROP CONSTRAINT descuentos_porcentaje_check,
    ALTER COLUMN nombre TYPE texto_no_vacio,
    ALTER COLUMN porcentaje TYPE porcentaje,
    ADD CONSTRAINT descuentos_nombre_unico UNIQUE (nombre);

-- 3. Medios de pago ------------------------------------------------------------------

DO $verificar$
BEGIN
    IF EXISTS (SELECT 1 FROM medios_pago WHERE convocatoria_id IS NOT NULL) THEN
        RAISE EXCEPTION 'Hay medios de pago propios de una convocatoria.';
    END IF;
END
$verificar$;
-- Un medio fuera de su período de vigencia queda deshabilitado.
UPDATE medios_pago SET habilitado = false
WHERE vigente_desde > current_date OR vigente_hasta < current_date;

ALTER TABLE medios_pago
    DROP CONSTRAINT medios_pago_datos_por_tipo,
    DROP CONSTRAINT medios_pago_archivo_id_fkey,
    DROP COLUMN convocatoria_id,
    DROP COLUMN permite_deposito,
    DROP COLUMN permite_transferencia,
    DROP COLUMN vigente_desde,
    DROP COLUMN vigente_hasta,
    ALTER COLUMN habilitado SET DEFAULT true,
    -- Columna fija que, con la FK compuesta, obliga a que el archivo sea un QR de pago
    -- (antes podía apuntar a cualquier archivo). En las cuentas bancarias archivo_id es
    -- NULL y la FK no se evalúa.
    ADD COLUMN archivo_tipo text NOT NULL DEFAULT 'qr_pago' CHECK (archivo_tipo = 'qr_pago'),
    ADD CONSTRAINT medios_pago_datos_por_tipo CHECK (
        (tipo = 'cuenta_bancaria'
            AND num_nulls(banco, tipo_cuenta, numero_cuenta, titular) = 0
            AND archivo_id IS NULL)
        OR
        (tipo = 'qr'
            AND archivo_id IS NOT NULL
            AND num_nonnulls(banco, tipo_cuenta, numero_cuenta, titular, nit) = 0));

-- 4. Archivos (antes que la FK de medios_pago, que necesita su superclave) -------------

ALTER TABLE archivos
    DROP CONSTRAINT archivos_tipo_check,
    DROP CONSTRAINT archivos_guia_titulacion_institucional,
    DROP COLUMN subido_por;
UPDATE archivos SET tipo = 'documento_informativo' WHERE tipo = 'guia';
UPDATE archivos SET tipo = 'afiche' WHERE tipo = 'imagen';
ALTER TABLE archivos
    ADD CONSTRAINT archivos_tipo_check CHECK (tipo IN (
        'brochure', 'afiche', 'documento_informativo', 'guia_titulacion', 'plantilla', 'qr_pago')),
    ADD CONSTRAINT archivos_institucionales
        CHECK (tipo NOT IN ('guia_titulacion', 'plantilla', 'qr_pago') OR convocatoria_id IS NULL),
    -- El brochure y el afiche siempre son de una convocatoria.
    ADD CONSTRAINT archivos_de_convocatoria
        CHECK (tipo NOT IN ('brochure', 'afiche') OR convocatoria_id IS NOT NULL),
    -- Superclave para que medios_pago solo pueda apuntar a un archivo de tipo QR.
    ADD CONSTRAINT archivos_id_tipo UNIQUE (id, tipo);

ALTER TABLE medios_pago
    ADD CONSTRAINT medios_pago_archivo_qr
        FOREIGN KEY (archivo_id, archivo_tipo) REFERENCES archivos (id, tipo);

-- 5. Planes de pago ------------------------------------------------------------------

ALTER TABLE planes_pago
    DROP CONSTRAINT planes_pago_pkey,
    DROP CONSTRAINT planes_pago_uno_por_convocatoria,
    DROP CONSTRAINT planes_pago_convocatoria_id_nombre_key,
    DROP CONSTRAINT planes_pago_a_credito,
    DROP CONSTRAINT planes_pago_cantidad_cuotas_check,
    DROP CONSTRAINT planes_pago_check,
    DROP CONSTRAINT planes_pago_check1,
    DROP CONSTRAINT planes_pago_check2,
    DROP CONSTRAINT planes_pago_monto_total_check,
    DROP CONSTRAINT planes_pago_pago_inicial_check,
    DROP COLUMN id,
    ADD CONSTRAINT planes_pago_pkey PRIMARY KEY (convocatoria_id),
    ALTER COLUMN nombre TYPE texto_no_vacio,
    ALTER COLUMN nombre SET DEFAULT 'Regular',
    ALTER COLUMN condiciones TYPE texto_no_vacio,
    ALTER COLUMN monto_total TYPE monto,
    ALTER COLUMN pago_inicial TYPE monto,
    ALTER COLUMN pago_inicial DROP NOT NULL,
    ALTER COLUMN cantidad_cuotas TYPE smallint,
    ALTER COLUMN cantidad_cuotas DROP NOT NULL,
    ALTER COLUMN monto_cuota TYPE monto,
    ADD CONSTRAINT planes_pago_total_positivo CHECK (monto_total > 0),
    ADD CONSTRAINT planes_pago_cuotas_positivas CHECK (cantidad_cuotas > 0 AND monto_cuota > 0),
    -- Pago inicial, cuotas y monto de cuota: los tres o ninguno.
    ADD CONSTRAINT planes_pago_cuotas_completas
        CHECK (num_nulls(pago_inicial, cantidad_cuotas, monto_cuota) IN (0, 3)),
    ADD CONSTRAINT planes_pago_total_cuadra
        CHECK (cantidad_cuotas IS NULL OR monto_total = pago_inicial + cantidad_cuotas * monto_cuota),
    ADD CONSTRAINT planes_pago_inicial_requerido
        CHECK (NOT requiere_pago_inicial_para_inscripcion OR coalesce(pago_inicial, 0) > 0);

-- 6. La sede pasa a la convocatoria --------------------------------------------------

ALTER TABLE convocatorias ADD COLUMN sede texto_no_vacio;
UPDATE convocatorias c SET sede = p.sede FROM programas p WHERE p.id = c.programa_id;
DO $verificar$
BEGIN
    IF EXISTS (SELECT 1 FROM convocatorias WHERE sede IS NULL) THEN
        RAISE EXCEPTION 'Hay convocatorias cuyo programa no tiene sede.';
    END IF;
END
$verificar$;
ALTER TABLE convocatorias ALTER COLUMN sede SET NOT NULL;
ALTER TABLE programas DROP COLUMN sede;

-- 7. Pasos y requisitos de inscripción -----------------------------------------------

DELETE FROM pasos_procedimiento WHERE NOT vigente;
ALTER TABLE pasos_procedimiento RENAME TO pasos_inscripcion;
ALTER INDEX pasos_procedimiento_pkey RENAME TO pasos_inscripcion_pkey;
ALTER TABLE pasos_inscripcion
    DROP COLUMN vigente,  -- elimina también el índice pasos_orden_vigente_unico
    ADD CONSTRAINT pasos_inscripcion_orden_unico UNIQUE NULLS NOT DISTINCT (tipo_programa_id, orden);

DELETE FROM requisitos_documentos WHERE NOT vigente;
ALTER TABLE requisitos_documentos RENAME TO requisitos_inscripcion;
ALTER INDEX requisitos_documentos_pkey RENAME TO requisitos_inscripcion_pkey;
ALTER TABLE requisitos_inscripcion
    DROP COLUMN vigente;  -- elimina también el índice requisitos_documento_vigente_unico
ALTER TABLE requisitos_inscripcion
    RENAME CONSTRAINT requisitos_plazo_solo_con_tolerancia TO requisitos_plazo_solo_no_indispensable;
-- Único por tipo de programa, sin distinguir mayúsculas ni espacios al borde
-- («Documento de identidad» = «documento de identidad »).
CREATE UNIQUE INDEX requisitos_inscripcion_unico
    ON requisitos_inscripcion (tipo_programa_id, lower(btrim(documento))) NULLS NOT DISTINCT;

DELETE FROM pasos_titulacion_diplomado WHERE NOT vigente;
ALTER TABLE pasos_titulacion_diplomado
    DROP COLUMN vigente,  -- elimina también el índice pasos_titulacion_orden_vigente_unico
    ADD CONSTRAINT pasos_titulacion_orden_unico UNIQUE (carrera_id, orden);

-- 8. Contactos institucionales -------------------------------------------------------

DELETE FROM contactos_institucionales WHERE NOT vigente;
ALTER TABLE contactos_institucionales
    DROP COLUMN interno,  -- elimina también contactos_institucionales_check (interno con teléfono)
    DROP COLUMN orden,
    DROP COLUMN vigente;  -- elimina también el índice contactos_institucionales_orden_vigente
ALTER TABLE contactos_institucionales
    RENAME CONSTRAINT contactos_institucionales_check1 TO contactos_con_medio;
CREATE INDEX contactos_por_tipo ON contactos_institucionales (tipo_contacto_id);

-- 9. Privilegios ---------------------------------------------------------------------

-- Lo que ya no rige se borra (antes se marcaba como no vigente).
GRANT DELETE ON descuentos, pasos_inscripcion, requisitos_inscripcion, pasos_titulacion_diplomado
    TO chatbot_aplicacion;
