-- 13: información académica de cada versión y configuración institucional.
--
-- Decisiones del 03/12/2026 (diseño cerrado con la usuaria):
--   · La carga de un programa nuevo es simple: el coordinador o el responsable
--     académico llena los campos de la versión y su plan a crédito. Lo institucional
--     (requisitos y pasos de inscripción, enlaces, regla del pago al contado) se
--     define una vez y vale para todos los programas.
--   · Se elimina `fuentes`: nadie «carga un documento para que el sistema aprenda».
--     La procedencia de las cargas iniciales queda en los comentarios de datos/.
--   · Los pasos de titulación vía diplomado son de la carrera, no de la inscripción.
--   · El 8 % al contado («pronto pago» en la V5) es una regla general; el monto lo
--     calcula la base con una vista y el chat solo lo lee.
--
-- Los datos que ya existen se trasladan aquí mismo, para que la base de desarrollo y
-- las bases de prueba (que aplican toda la secuencia) queden iguales.

-- --- Información académica de cada versión -----------------------------------------

-- objetivo: el objetivo general y, si los hay, los específicos, en un solo texto.
-- `resumen` lo reemplaza el objetivo y `aprendizajes` se superpone con el perfil de
-- egreso. La V5 recibe su objetivo y su perfil de egreso en la carga 07.
ALTER TABLE convocatorias
    ADD COLUMN objetivo text CHECK (btrim(objetivo) <> ''),
    ADD COLUMN perfil_egreso text CHECK (btrim(perfil_egreso) <> ''),
    ADD COLUMN horas_academicas integer CHECK (horas_academicas > 0),
    DROP COLUMN resumen,
    DROP COLUMN aprendizajes;

-- --- Contactos de departamentos y carreras -------------------------------------------

-- Teléfonos con el mismo formato que docentes. El nombre se publica en datos/; el
-- teléfono se carga solo en local o desde el panel, nunca en el repositorio.
ALTER TABLE departamentos
    ADD COLUMN coordinador_nombre text CHECK (btrim(coordinador_nombre) <> ''),
    ADD COLUMN coordinador_telefono text CHECK (coordinador_telefono ~ '^\+[1-9][0-9]{7,14}$'),
    ADD CONSTRAINT departamentos_telefono_con_nombre
        CHECK (coordinador_telefono IS NULL OR coordinador_nombre IS NOT NULL);

ALTER TABLE carreras
    ADD COLUMN responsable_academico_nombre text
        CHECK (btrim(responsable_academico_nombre) <> ''),
    ADD COLUMN responsable_academico_telefono text
        CHECK (responsable_academico_telefono ~ '^\+[1-9][0-9]{7,14}$'),
    ADD CONSTRAINT carreras_telefono_con_nombre
        CHECK (responsable_academico_telefono IS NULL OR responsable_academico_nombre IS NOT NULL);

-- --- Pasos de titulación vía diplomado (por carrera) -----------------------------------

-- Lo que una carrera pide a sus estudiantes que usan el diplomado como modalidad de
-- titulación. El chat los muestra solo al perfil «titulacion_diplomado», intercalados
-- con los pasos institucionales por `orden` (cada grupo usa los números que el otro
-- deja libres). La carrera es la del programa, que coincide con la del estudiante.
-- Marcadores: {carrera} {director} {responsable} {coordinador}
CREATE TABLE pasos_titulacion_diplomado (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    carrera_id bigint NOT NULL REFERENCES carreras (id),
    orden integer NOT NULL CHECK (orden > 0),
    instruccion text NOT NULL CHECK (btrim(instruccion) <> ''),
    vigente boolean NOT NULL DEFAULT true,
    CONSTRAINT pasos_titulacion_marcadores_conocidos CHECK (
        instruccion !~ '\{(?!(carrera|director|responsable|coordinador)\})'
    )
);

CREATE UNIQUE INDEX pasos_titulacion_orden_vigente_unico
    ON pasos_titulacion_diplomado (carrera_id, orden)
    WHERE vigente;

-- Se trasladan los pasos que hoy son exclusivos de ese perfil (los 1, 2 y 4 de la V5),
-- a la carrera de su programa. La agenda deja de ser una columna de carreras: su
-- enlace queda escrito en el texto del paso. La carga 05 ajusta la redacción del
-- paso 1 («La docente encargada» → la responsable académica).
INSERT INTO pasos_titulacion_diplomado (carrera_id, orden, instruccion, vigente)
SELECT p.carrera_id,
       pp.orden,
       replace(pp.instruccion, '{agenda}', coalesce(ca.enlace_agenda_titulacion, '{agenda}')),
       pp.vigente
FROM pasos_procedimiento pp
JOIN convocatorias c ON c.id = pp.convocatoria_id
JOIN programas p ON p.id = c.programa_id
JOIN carreras ca ON ca.id = p.carrera_id
WHERE EXISTS (
    SELECT 1 FROM pasos_perfiles pf
    WHERE pf.paso_id = pp.id AND pf.perfil = 'titulacion_diplomado'
);

DELETE FROM pasos_procedimiento pp
WHERE EXISTS (SELECT 1 FROM pasos_perfiles pf WHERE pf.paso_id = pp.id);

ALTER TABLE carreras DROP COLUMN enlace_agenda_titulacion;

-- --- Pasos de inscripción: solo institucionales ------------------------------------------

-- Los pasos que quedan (los 3, 5 y 6 de la V5) aplican a todos los perfiles y a todos
-- los programas. Si una carrera tuviera pasos con el mismo orden, sería un error de
-- carga: se detiene la migración en lugar de mezclar pasos de versiones distintas.
DO $pasos$
BEGIN
    IF EXISTS (
        SELECT orden FROM pasos_procedimiento WHERE vigente GROUP BY orden HAVING count(*) > 1
    ) THEN
        RAISE EXCEPTION 'Hay pasos de inscripción de distintas versiones con el mismo orden.';
    END IF;
END
$pasos$;

DROP TABLE pasos_perfiles;

ALTER TABLE pasos_procedimiento
    DROP COLUMN convocatoria_id,
    DROP COLUMN fuente_id,
    DROP CONSTRAINT pasos_marcadores_conocidos,
    -- {coordinador}: el coordinador del departamento del programa.
    ADD CONSTRAINT pasos_marcadores_conocidos CHECK (
        instruccion !~ '\{(?!(formulario|planes|coordinador)\})'
    );

CREATE UNIQUE INDEX pasos_orden_vigente_unico ON pasos_procedimiento (orden) WHERE vigente;

-- --- Requisitos de inscripción: solo institucionales -------------------------------------

-- `prioridad` pasa a ser un sí/no. Qué significa «indispensable» es una regla del
-- dominio (app/dominio/inscripcion.py): todos los documentos son obligatorios, pero
-- sin uno indispensable la inscripción no se acepta; los demás pueden entregarse
-- después, dentro de su plazo si lo tienen. La tabla estaba vacía.
DROP TABLE requisitos_perfiles;

ALTER TABLE requisitos_documentos
    ADD COLUMN indispensable boolean NOT NULL DEFAULT false;

UPDATE requisitos_documentos SET indispensable = (prioridad = 'indispensable');

ALTER TABLE requisitos_documentos
    DROP COLUMN prioridad,  -- arrastra el CHECK que la combinaba con el plazo
    DROP COLUMN convocatoria_id,
    DROP COLUMN fuente_id,
    ADD CONSTRAINT requisitos_plazo_solo_con_tolerancia
        CHECK (NOT indispensable OR plazo_entrega IS NULL);

CREATE UNIQUE INDEX requisitos_documento_vigente_unico
    ON requisitos_documentos (documento)
    WHERE vigente;

-- --- Enlaces ----------------------------------------------------------------------------

-- formulario_inscripcion: la plataforma institucional, nunca uno propio de una versión.
-- normas_posgrado: las Normas Específicas de Postgrado que la persona firma.
-- grupo_estudiantes: el grupo de WhatsApp de una versión.
-- Se quita grupo_docentes y, con él, la invitación de docentes a un grupo.
DELETE FROM envios_invitacion
WHERE enlace_id IN (SELECT id FROM enlaces WHERE tipo = 'grupo_docentes');
DELETE FROM enlaces WHERE tipo = 'grupo_docentes';

ALTER TABLE enlaces
    DROP CONSTRAINT enlaces_tipo_check,
    DROP CONSTRAINT enlaces_check,
    ADD CONSTRAINT enlaces_tipo_check
        CHECK (tipo IN ('formulario_inscripcion', 'normas_posgrado', 'grupo_estudiantes')),
    ADD CONSTRAINT enlaces_alcance_por_tipo
        CHECK ((tipo = 'grupo_estudiantes') = (convocatoria_id IS NOT NULL));

-- El trigger depende de docente_id: se quita antes y se vuelve a crear después.
DROP TRIGGER envios_invitacion_validar ON envios_invitacion;

ALTER TABLE envios_invitacion
    DROP CONSTRAINT envios_un_destinatario,
    DROP COLUMN docente_id,  -- arrastra el índice envios_docente_unico
    ALTER COLUMN inscripcion_id SET NOT NULL;

-- Solo queda un destinatario posible: una inscripción vigente de la versión del grupo.
CREATE OR REPLACE FUNCTION validar_envio_invitacion() RETURNS trigger
LANGUAGE plpgsql AS $funcion$
DECLARE
    grupo enlaces%ROWTYPE;
BEGIN
    SELECT * INTO grupo FROM enlaces WHERE id = NEW.enlace_id;

    IF NOT grupo.vigente THEN
        RAISE EXCEPTION 'El enlace % no está vigente.', NEW.enlace_id
            USING ERRCODE = 'check_violation';
    END IF;

    IF grupo.tipo <> 'grupo_estudiantes' OR NOT EXISTS (
        SELECT 1 FROM inscripciones i
        WHERE i.id = NEW.inscripcion_id
          AND i.convocatoria_id = grupo.convocatoria_id
          AND i.retirada_en IS NULL
    ) THEN
        RAISE EXCEPTION 'La inscripción % no corresponde al grupo de estudiantes %.',
            NEW.inscripcion_id, NEW.enlace_id USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END
$funcion$;

CREATE TRIGGER envios_invitacion_validar
    BEFORE INSERT OR UPDATE OF enlace_id, inscripcion_id ON envios_invitacion
    FOR EACH ROW EXECUTE FUNCTION validar_envio_invitacion();

-- --- Pagos: el plan a crédito de cada versión y la regla del pago al contado ------------

-- descuentos.perfil vacío = todos los perfiles. por_pago_al_contado marca la regla
-- que rebaja el precio cuando se paga todo de una vez: no depende del perfil ni de un
-- grupo, y el chat la muestra como un plan más, no como un descuento por perfil.
ALTER TABLE descuentos
    ALTER COLUMN perfil DROP NOT NULL,
    DROP COLUMN fuente_id,
    ADD COLUMN por_pago_al_contado boolean NOT NULL DEFAULT false,
    ADD CONSTRAINT descuentos_contado_para_todos
        CHECK (NOT por_pago_al_contado OR (perfil IS NULL AND NOT es_grupal));

-- Cada versión guarda un solo plan: el plan a crédito (precio, matrícula, número de
-- cuotas y monto de cada cuota; la tabla ya exige que cuadren). El plan al contado
-- sale de la regla general. La V5 tenía guardado su «Pronto pago»: lo reemplaza la regla.
DELETE FROM planes_pago WHERE cantidad_cuotas = 0;

ALTER TABLE planes_pago
    ADD CONSTRAINT planes_pago_a_credito CHECK (cantidad_cuotas > 0),
    ADD CONSTRAINT planes_pago_uno_por_convocatoria UNIQUE (convocatoria_id);

-- Planes que el chat ofrece: el plan a crédito y, si hay una regla vigente de pago al
-- contado que alcance a la versión, el plan al contado calculado con ella. Gana la
-- regla más específica: la de la versión, la de su tipo de programa y la general.
CREATE VIEW planes_ofrecidos AS
SELECT pp.convocatoria_id,
       1 AS orden,
       pp.nombre,
       pp.moneda,
       pp.monto_total,
       pp.pago_inicial,
       pp.requiere_pago_inicial_para_inscripcion,
       pp.cantidad_cuotas,
       pp.monto_cuota,
       NULL::numeric(5, 2) AS porcentaje_descuento,
       pp.condiciones
FROM planes_pago pp
UNION ALL
SELECT pp.convocatoria_id,
       2 AS orden,
       'Al contado (pronto pago)' AS nombre,
       pp.moneda,
       contado.monto,
       contado.monto,
       true,
       0,
       NULL,
       regla.porcentaje,
       regla.condiciones
FROM planes_pago pp
JOIN convocatorias c ON c.id = pp.convocatoria_id
JOIN programas p ON p.id = c.programa_id
CROSS JOIN LATERAL (
    SELECT d.porcentaje, d.condiciones
    FROM descuentos d
    WHERE d.vigente
      AND d.por_pago_al_contado
      AND (d.convocatoria_id = c.id
           OR (d.convocatoria_id IS NULL AND (d.tipo_programa IS NULL OR d.tipo_programa = p.tipo)))
    ORDER BY d.convocatoria_id IS NULL, d.tipo_programa IS NULL, d.id
    LIMIT 1
) regla
CROSS JOIN LATERAL (
    SELECT round(pp.monto_total * (100 - regla.porcentaje) / 100, 2) AS monto
) contado;

-- --- Sin `fuentes` ------------------------------------------------------------------------

ALTER TABLE modulos DROP COLUMN fuente_id;
ALTER TABLE reglas_generales DROP COLUMN fuente_id;
DROP TABLE fuentes;

-- --- Permisos del rol de la aplicación ----------------------------------------------------

-- La tabla nueva recibe los permisos por defecto de la migración 08 (leer, agregar y
-- actualizar). La vista solo se lee.
REVOKE INSERT, UPDATE ON planes_ofrecidos FROM chatbot_aplicacion;
