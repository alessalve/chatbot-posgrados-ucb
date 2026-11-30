-- Carga 03: organización académica, enlace institucional de inscripción, medios de
-- pago comunes y pasos de inscripción de la V5 de Ciberseguridad.
-- Requiere la migración 04 y las cargas 01 y 02.
-- Fuente de los pasos: indicaciones de la docente encargada del diplomado (22/11/2026).

DO $carga$
DECLARE
    id_programa bigint;
    id_convocatoria bigint;
    id_departamento bigint;
    id_carrera bigint;
    id_fuente bigint;
    id_paso bigint;
    paso record;
BEGIN
    SELECT p.id, c.id INTO STRICT id_programa, id_convocatoria
    FROM convocatorias c
    JOIN programas p ON p.id = c.programa_id
    WHERE p.nombre = 'Diplomado en Ciberseguridad de Desarrollo y Operaciones'
      AND p.sede = 'Cochabamba'
      AND c.numero_version = 5;

    IF EXISTS (SELECT 1 FROM pasos_procedimiento WHERE convocatoria_id = id_convocatoria) THEN
        RAISE EXCEPTION 'Los pasos de inscripción de la V5 ya están cargados.';
    END IF;

    -- Organización académica del programa.
    INSERT INTO departamentos (nombre)
    VALUES ('Ingeniería y Ciencias Exactas')
    ON CONFLICT (nombre) DO NOTHING;

    SELECT id INTO STRICT id_departamento
    FROM departamentos WHERE nombre = 'Ingeniería y Ciencias Exactas';

    INSERT INTO carreras (departamento_id, nombre, director_nombre, enlace_agenda_titulacion)
    VALUES (
        id_departamento,
        'Ingeniería de Sistemas',
        'Wendoline Arteaga',
        'https://calendar.app.google/XY2xHZBMdYuAHQWSA'
    )
    ON CONFLICT (departamento_id, nombre) DO NOTHING;

    SELECT id INTO STRICT id_carrera
    FROM carreras
    WHERE departamento_id = id_departamento AND nombre = 'Ingeniería de Sistemas';

    UPDATE programas
    SET departamento_id = id_departamento, carrera_id = id_carrera
    WHERE id = id_programa;

    -- La plataforma de inscripción es la misma para todos los programas.
    INSERT INTO enlaces (convocatoria_id, tipo, url, descripcion)
    SELECT NULL, 'formulario_inscripcion',
           'https://posgrado-form.inteligencianegociosucb.cloud/',
           'Plataforma institucional de inscripción a posgrados'
    WHERE NOT EXISTS (
        SELECT 1 FROM enlaces
        WHERE convocatoria_id IS NULL AND tipo = 'formulario_inscripcion' AND vigente
    );

    -- La cuenta bancaria cargada con la V5 es institucional.
    UPDATE medios_pago
    SET convocatoria_id = NULL
    WHERE convocatoria_id = id_convocatoria AND tipo = 'cuenta_bancaria';

    INSERT INTO fuentes (descripcion, proporcionada_por, recibida_en)
    VALUES (
        'Indicaciones para la inscripción a la V5 de Ciberseguridad',
        'Docente encargada del diplomado',
        DATE '2026-11-22'
    )
    RETURNING id INTO id_fuente;

    -- Pasos en orden. perfiles vacío = aplica a todos.
    FOR paso IN
        SELECT *
        FROM (VALUES
            (1, ARRAY['titulacion_diplomado'],
             'Verifica que solo te quede pendiente Taller de Grado 2. La docente encargada '
             'lo revisará mediante un documento que enviará a cada postulante.'),
            (2, ARRAY['titulacion_diplomado'],
             'Agenda una cita con la dirección de la carrera de {carrera} ({director}) para '
             'que autorice tu formulario de titulación vía diplomado: {agenda}. Si no podrás '
             'asistir, libera el espacio con 24 horas de anticipación.'),
            (3, ARRAY[]::text[],
             'Completa el formulario de inscripción: {formulario}'),
            (4, ARRAY['titulacion_diplomado'],
             'En la sección donde el formulario solicita el Diploma Académico, sube tu '
             'formulario de titulación vía diplomado autorizado.'),
            (5, ARRAY[]::text[],
             'El formulario te generará un QR para el pago inicial: {planes}.'),
            (6, ARRAY[]::text[],
             'Realiza el pago y sube el comprobante en el formulario.')
        ) AS pasos(orden, perfiles, instruccion)
    LOOP
        INSERT INTO pasos_procedimiento (convocatoria_id, orden, instruccion, fuente_id)
        VALUES (id_convocatoria, paso.orden, paso.instruccion, id_fuente)
        RETURNING id INTO id_paso;

        INSERT INTO pasos_perfiles (paso_id, perfil)
        SELECT id_paso, unnest(paso.perfiles);
    END LOOP;

    -- Regla general para todos los tipos de programa.
    INSERT INTO reglas_generales (tipo_programa, tema, texto, fuente_id)
    SELECT NULL, 'diploma_academico',
           'Si vives en otro departamento, puedes tramitar tu diploma académico en '
           'cualquier sede de la UCB: Cochabamba, La Paz, Santa Cruz, Sucre, Oruro o '
           'Tarija, donde te quede más cerca.',
           id_fuente
    WHERE NOT EXISTS (
        SELECT 1 FROM reglas_generales WHERE tema = 'diploma_academico' AND vigente
    );
END;
$carga$;
