DO $carga$
DECLARE
    id_convocatoria bigint;
    id_modulo bigint;
    id_docente bigint;
    asignacion record;
BEGIN
    SELECT c.id INTO STRICT id_convocatoria
    FROM convocatorias c
    JOIN programas p ON p.id = c.programa_id
    WHERE p.nombre = 'Diplomado en Ciberseguridad de Desarrollo y Operaciones'
      AND p.sede = 'Cochabamba'
      AND c.numero_version = 5;

    LOCK TABLE docentes IN SHARE ROW EXCLUSIVE MODE;

    FOR asignacion IN
        SELECT *
        FROM (VALUES
            (1, 'Ismael Antonio Delgado Huanca', 'Maestría'),
            (2, 'Juan Alberto Fajardo Canaza', 'Diplomado'),
            (3, 'Wilson Felix Morales Machicado', 'Maestría'),
            (4, 'Daniel Alejandro Ojalvo Canedo', 'Maestría'),
            (5, 'Abel Raúl Díaz Castillo', 'Maestría'),
            (6, 'Yanina Anatolievna Galaburda', 'Maestría')
        ) AS nomina(orden, nombre_completo, grado_academico)
    LOOP
        SELECT m.id INTO STRICT id_modulo
        FROM modulos m
        WHERE m.convocatoria_id = id_convocatoria
          AND m.orden = asignacion.orden;

        id_docente := (
            SELECT d.id
            FROM docentes d
            WHERE d.nombre_completo = asignacion.nombre_completo
              AND d.grado_academico = asignacion.grado_academico
        );

        IF id_docente IS NULL THEN
            INSERT INTO docentes (nombre_completo, grado_academico)
            VALUES (asignacion.nombre_completo, asignacion.grado_academico)
            RETURNING id INTO id_docente;
        END IF;

        INSERT INTO modulos_docentes (modulo_id, docente_id)
        VALUES (id_modulo, id_docente)
        ON CONFLICT (modulo_id, docente_id) DO NOTHING;
    END LOOP;
END;
$carga$;