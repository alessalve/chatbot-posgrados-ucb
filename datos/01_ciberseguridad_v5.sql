DO $carga$
DECLARE
    id_programa bigint;
    id_convocatoria bigint;
BEGIN
    LOCK TABLE programas IN SHARE ROW EXCLUSIVE MODE;

    IF EXISTS (
        SELECT 1
        FROM programas
        WHERE nombre = 'Diplomado en Ciberseguridad de Desarrollo y Operaciones'
          AND sede = 'Cochabamba'
    ) THEN
        RAISE EXCEPTION 'El diplomado ya existe en Cochabamba. Revisa la carga anterior.';
    END IF;

    INSERT INTO programas (nombre, tipo, area, sede)
    VALUES (
        'Diplomado en Ciberseguridad de Desarrollo y Operaciones',
        'diplomado',
        'Ingeniería y tecnología',
        'Cochabamba'
    )
    RETURNING id INTO id_programa;

    INSERT INTO convocatorias (
        programa_id, numero_version, resumen, publico_objetivo, aprendizajes,
        modalidad, descripcion_modalidad,
        fecha_inicio_programada, fecha_fin_programada, estado_oferta
    )
    VALUES (
        id_programa,
        5,
        'Diplomado sobre la integración de la seguridad en el desarrollo y las operaciones de software.',
        'Profesionales de Ingeniería de Sistemas y áreas afines.',
        'Desarrollo seguro de software, evaluación de seguridad, mitigación de amenazas y prácticas de DevSecOps.',
        'virtual',
        'Las actividades se realizan en línea e incluyen sesiones en vivo.',
        DATE '2026-11-24',
        DATE '2027-06-09',
        'inscripciones_abiertas'
    )
    RETURNING id INTO id_convocatoria;

    INSERT INTO modulos (
        convocatoria_id, orden, nombre, tipo, descripcion,
        fecha_inicio_programada, fecha_fin_programada, fechas_clase_programadas
    )
    VALUES
        (
            id_convocatoria, 1,
            'Fundamentos de Seguridad en el Ciclo de Desarrollo de Software', 'modulo',
            'Introduce la gestión de riesgos y las prácticas de desarrollo seguro a lo largo del ciclo de vida del software.',
            DATE '2026-11-24', DATE '2026-12-11',
            ARRAY['2026-11-24', '2026-11-27', '2026-12-02',
                  '2026-12-04', '2026-12-09', '2026-12-11']::date[]
        ),
        (
            id_convocatoria, 2, 'Pruebas de Penetración', 'modulo',
            'Aborda la evaluación de seguridad en entornos autorizados y la comunicación de hallazgos para su corrección.',
            DATE '2027-01-12', DATE '2027-01-28',
            ARRAY['2027-01-12', '2027-01-14', '2027-01-19',
                  '2027-01-21', '2027-01-26', '2027-01-28']::date[]
        ),
        (
            id_convocatoria, 3, 'Código Malicioso y Contramedidas', 'modulo',
            'Estudia la identificación de amenazas, las contramedidas y la respuesta a incidentes.',
            DATE '2027-02-10', DATE '2027-02-26',
            ARRAY['2027-02-10', '2027-02-12', '2027-02-17',
                  '2027-02-19', '2027-02-24', '2027-02-26']::date[]
        ),
        (
            id_convocatoria, 4, 'Seguridad en Aplicaciones Web', 'modulo',
            'Aborda el desarrollo seguro de aplicaciones web y la prevención de vulnerabilidades comunes.',
            DATE '2027-03-10', DATE '2027-03-31',
            ARRAY['2027-03-10', '2027-03-12', '2027-03-17',
                  '2027-03-19', '2027-03-24', '2027-03-31']::date[]
        ),
        (
            id_convocatoria, 5, 'Seguridad en Desarrollo y Operaciones', 'modulo',
            'Explica cómo integrar controles de seguridad y automatizar verificaciones durante el desarrollo, el despliegue y la operación.',
            DATE '2027-04-14', DATE '2027-04-30',
            ARRAY['2027-04-14', '2027-04-16', '2027-04-21',
                  '2027-04-23', '2027-04-28', '2027-04-30']::date[]
        ),
        (
            id_convocatoria, 6, 'Trabajo final', 'trabajo_final',
            'Integra lo aprendido en el diplomado mediante una monografía.',
            DATE '2027-05-12', DATE '2027-06-09',
            ARRAY['2027-05-12', '2027-05-19', '2027-05-26',
                  '2027-06-02', '2027-06-04', '2027-06-09']::date[]
        );

    INSERT INTO planes_pago (
        convocatoria_id, nombre, monto_total, pago_inicial,
        requiere_pago_inicial_para_inscripcion, cantidad_cuotas, monto_cuota
    )
    VALUES
        (id_convocatoria, 'Regular', 4300.00, 1000.00, true, 4, 825.00),
        (id_convocatoria, 'Pronto pago', 3956.00, 3956.00, true, 0, NULL);

    INSERT INTO medios_pago (
        convocatoria_id, tipo, banco, tipo_cuenta, numero_cuenta, titular, nit,
        permite_deposito, permite_transferencia, habilitado
    )
    VALUES (
        id_convocatoria, 'cuenta_bancaria', 'Banco BISA', 'Corriente', '25020294',
        'Universidad Católica Boliviana "San Pablo"', '1020141023',
        true, true, true
    );
END;
$carga$;