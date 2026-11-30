-- 09: inscripciones confirmadas, invitaciones a los grupos de WhatsApp e
-- importación de planillas.
--
-- Correcciones del análisis del 30/11/2026 incorporadas aquí:
--   3  la inscripción guarda el perfil con el que la persona se inscribió
--   12 cada importación dice qué planilla es (y por tanto qué tabla)
--   13 el grupo de una invitación es del tipo y de la convocatoria del destinatario
--      (lo valida un trigger) y nadie recibe dos veces la misma invitación

-- Teléfono de los docentes para invitarlos a su grupo. Se carga desde el panel,
-- nunca desde el repositorio.
ALTER TABLE docentes
    ADD COLUMN telefono text CHECK (telefono ~ '^\+[1-9][0-9]{7,14}$');

-- --- Inscripciones -----------------------------------------------------------------------

-- El coordinador confirma la inscripción según la plataforma institucional, que sigue
-- siendo la fuente oficial. Esta tabla decide quién puede recibir el enlace del grupo.
CREATE TABLE inscripciones (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    interesado_id bigint NOT NULL REFERENCES interesados (id) ON DELETE CASCADE,
    convocatoria_id bigint NOT NULL REFERENCES convocatorias (id),
    perfil text NOT NULL REFERENCES perfiles_postulante (codigo),
    confirmado_por bigint NOT NULL REFERENCES usuarios (id),
    confirmado_en timestamptz NOT NULL DEFAULT now(),
    retirada_en timestamptz,  -- la persona se retiró: deja de estar vigente
    version integer NOT NULL DEFAULT 1 CHECK (version > 0)
);

CREATE UNIQUE INDEX inscripciones_vigente_unica
    ON inscripciones (interesado_id, convocatoria_id)
    WHERE retirada_en IS NULL;
CREATE INDEX inscripciones_convocatoria ON inscripciones (convocatoria_id) WHERE retirada_en IS NULL;

-- --- Invitaciones ----------------------------------------------------------------------------

-- Destinatario: una inscripción o un docente, exactamente uno (arco exclusivo).
-- Un mensaje que inicia la universidad necesita una plantilla aprobada por Meta,
-- salvo que la persona haya escrito en las últimas 24 horas.
CREATE TABLE envios_invitacion (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    enlace_id bigint NOT NULL REFERENCES enlaces (id),
    inscripcion_id bigint REFERENCES inscripciones (id) ON DELETE CASCADE,
    docente_id bigint REFERENCES docentes (id),
    estado text NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'enviado', 'fallido')),
    plantilla_meta text,
    id_mensaje_meta text UNIQUE,
    detalle_error text,
    solicitado_por bigint NOT NULL REFERENCES usuarios (id),
    solicitado_en timestamptz NOT NULL DEFAULT now(),
    enviado_en timestamptz,
    CONSTRAINT envios_un_destinatario CHECK ((inscripcion_id IS NULL) <> (docente_id IS NULL)),
    CONSTRAINT envios_enviado_con_fecha_e_id
        CHECK ((estado = 'enviado') = (enviado_en IS NOT NULL AND id_mensaje_meta IS NOT NULL)),
    CONSTRAINT envios_fallido_con_detalle CHECK (estado <> 'fallido' OR detalle_error IS NOT NULL)
);

-- Nadie recibe dos veces la misma invitación; un envío fallido se puede reintentar.
CREATE UNIQUE INDEX envios_inscripcion_unico
    ON envios_invitacion (enlace_id, inscripcion_id)
    WHERE inscripcion_id IS NOT NULL AND estado <> 'fallido';
CREATE UNIQUE INDEX envios_docente_unico
    ON envios_invitacion (enlace_id, docente_id)
    WHERE docente_id IS NOT NULL AND estado <> 'fallido';

-- El grupo debe corresponder al destinatario: el de estudiantes de la convocatoria de
-- la inscripción vigente, o el de docentes de una convocatoria en la que el docente
-- dicta algún módulo. Un CHECK no puede consultar otras tablas; un trigger sí.
CREATE FUNCTION validar_envio_invitacion() RETURNS trigger
LANGUAGE plpgsql AS $funcion$
DECLARE
    grupo enlaces%ROWTYPE;
BEGIN
    SELECT * INTO grupo FROM enlaces WHERE id = NEW.enlace_id;

    IF NOT grupo.vigente THEN
        RAISE EXCEPTION 'El enlace % no está vigente.', NEW.enlace_id
            USING ERRCODE = 'check_violation';
    END IF;

    IF NEW.inscripcion_id IS NOT NULL THEN
        IF grupo.tipo <> 'grupo_estudiantes' OR NOT EXISTS (
            SELECT 1 FROM inscripciones i
            WHERE i.id = NEW.inscripcion_id
              AND i.convocatoria_id = grupo.convocatoria_id
              AND i.retirada_en IS NULL
        ) THEN
            RAISE EXCEPTION 'La inscripción % no corresponde al grupo de estudiantes %.',
                NEW.inscripcion_id, NEW.enlace_id USING ERRCODE = 'check_violation';
        END IF;
    ELSIF grupo.tipo <> 'grupo_docentes' OR NOT EXISTS (
        SELECT 1 FROM modulos_docentes md
        JOIN modulos m ON m.id = md.modulo_id
        WHERE md.docente_id = NEW.docente_id
          AND m.convocatoria_id = grupo.convocatoria_id
    ) THEN
        RAISE EXCEPTION 'El docente % no dicta en la convocatoria del grupo %.',
            NEW.docente_id, NEW.enlace_id USING ERRCODE = 'check_violation';
    END IF;

    RETURN NEW;
END
$funcion$;

CREATE TRIGGER envios_invitacion_validar
    BEFORE INSERT OR UPDATE OF enlace_id, inscripcion_id, docente_id ON envios_invitacion
    FOR EACH ROW EXECUTE FUNCTION validar_envio_invitacion();

-- --- Importación de planillas -------------------------------------------------------------------

-- La base es la fuente principal; la planilla Excel se descarga, se edita y se
-- devuelve. Cada fila trae id y version: si la versión no coincide, es un conflicto
-- y no se sobrescribe. Reimportar el mismo archivo deja las filas «sin cambios».
CREATE TABLE importaciones_planilla (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tipo text NOT NULL CHECK (tipo IN ('interesados', 'intereses', 'inscripciones')),
    nombre_archivo text NOT NULL CHECK (btrim(nombre_archivo) <> ''),
    hash_archivo char(64) NOT NULL CHECK (hash_archivo ~ '^[0-9a-f]{64}$'),
    usuario_id bigint NOT NULL REFERENCES usuarios (id),
    importada_en timestamptz NOT NULL DEFAULT now(),
    filas_aceptadas integer NOT NULL DEFAULT 0 CHECK (filas_aceptadas >= 0),
    filas_sin_cambios integer NOT NULL DEFAULT 0 CHECK (filas_sin_cambios >= 0),
    filas_rechazadas integer NOT NULL DEFAULT 0 CHECK (filas_rechazadas >= 0),
    filas_en_conflicto integer NOT NULL DEFAULT 0 CHECK (filas_en_conflicto >= 0)
);

CREATE TABLE importaciones_detalle (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    importacion_id bigint NOT NULL REFERENCES importaciones_planilla (id) ON DELETE CASCADE,
    fila integer NOT NULL CHECK (fila > 0),
    registro_id bigint,  -- de la tabla que indica importaciones_planilla.tipo
    resultado text NOT NULL CHECK (resultado IN ('aceptada', 'sin_cambios', 'rechazada', 'conflicto')),
    motivo text,
    CONSTRAINT importaciones_detalle_fila_unica UNIQUE (importacion_id, fila),
    -- Una fila rechazada o en conflicto dice por qué.
    CONSTRAINT importaciones_detalle_motivo
        CHECK (resultado IN ('aceptada', 'sin_cambios') OR btrim(coalesce(motivo, '')) <> '')
);
