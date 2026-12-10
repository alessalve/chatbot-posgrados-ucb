-- Carga 06: tres diplomados de la carrera de Ingeniería Industrial.
-- Requiere la migración 13.
--
-- Procedencia (brochures en PDF, recibidos el 30/11/2026):
--   SIG · Sistemas Integrados de Gestión de Calidad, Seguridad y Medio Ambiente, 4.ª versión
--   CD  · Ciencia de Datos y Machine Learning, versión 4
--   AR  · Automatización y Robótica Industrial, versión 3
-- La carrera (Ingeniería Industrial) la indicó la usuaria; los PDF no la nombran.
--
-- Criterios acordados con la usuaria (03/12/2026):
--   · Los textos se copian de los PDF; solo se corrigen la ortografía y las palabras
--     pegadas (por ejemplo «integrencalidad», «Miniterio», «modulo», «contara»).
--   · Fechas de inicio reales del PDF; la fecha de conclusión no consta. Las tres ya
--     empezaron, por eso quedan «en curso». Para probar el chat como si estuvieran
--     abiertas se usa un script local y reversible, nunca esta carga.
--   · Duración redondeada a meses enteros: AR dice 5,5 meses → 6.
--   · Modalidad de SIG: virtual (sus requisitos hablan de la «modalidad virtual»).
--   · El plantel está en el mismo orden que los módulos: docente 1 → módulo 1, y así.
--     En CD, el módulo 7 (taller de la monografía) queda sin docente.
--   · Grado académico por el prefijo: Mgr. → Maestría, PhD. → Doctorado, Ing. → Licenciatura.
--   · Cada versión guarda solo su plan a crédito; el plan al contado (8 %) lo calcula
--     la vista planes_ofrecidos con la regla general de la carga 05.
--   · Lo que no consta en los PDF queda vacío: área, público objetivo, horas de CD y AR.
--   · Los teléfonos de los brochures no se registran (no se conoce a quién pertenecen).

DO $carga$
DECLARE
    id_departamento bigint;
    id_carrera bigint;
    id_programa bigint;
    id_convocatoria bigint;
    id_modulo bigint;
    id_docente bigint;
    version_programa record;
    modulo record;
    docente record;
BEGIN
    LOCK TABLE programas IN SHARE ROW EXCLUSIVE MODE;
    LOCK TABLE docentes IN SHARE ROW EXCLUSIVE MODE;

    SELECT id INTO STRICT id_departamento
    FROM departamentos WHERE nombre = 'Ingeniería y Ciencias Exactas';

    IF EXISTS (
        SELECT 1 FROM carreras
        WHERE departamento_id = id_departamento AND nombre = 'Ingeniería Industrial'
    ) THEN
        RAISE EXCEPTION 'La carrera de Ingeniería Industrial ya existe. Revisa la carga anterior.';
    END IF;

    INSERT INTO carreras (departamento_id, nombre)
    VALUES (id_departamento, 'Ingeniería Industrial')
    RETURNING id INTO id_carrera;

    -- --- Programas y versiones -------------------------------------------------------

    FOR version_programa IN
        SELECT *
        FROM (VALUES
            (
                'SIG',
                'Diplomado en Sistemas Integrados de Gestión de Calidad, Seguridad y Medio Ambiente',
                4, DATE '2026-09-15', 5, 800,
                'virtual',
                NULL,
                'Martes y jueves de 19:00 a 22:00; sábado de 8:00 a 11:00',
                'Capacitar a los participantes en la implementación y gestión de sistemas que '
                'integren calidad, medio ambiente, y seguridad y salud ocupacional, conforme a '
                'normativas nacionales e internacionales. Es parte de los títulos aceptados para '
                'tramitar el registro de Profesionales SySO del Ministerio de Trabajo.',
                'El egresado de un diplomado en Sistemas Integrados de Gestión de Calidad, '
                'Seguridad y Medio Ambiente está capacitado para diseñar, implementar y mejorar '
                'sistemas integrados basados en normas internacionales como ISO 9001, ISO 14001 '
                'e ISO 45001. Posee habilidades en gestión de riesgos, auditorías internas, '
                'cumplimiento normativo y mejora continua, además de liderazgo para fomentar una '
                'cultura organizacional sostenible.',
                5000.00, 920.00, 5, 816.00
            ),
            (
                'CD',
                'Diplomado en Ciencia de Datos y Machine Learning',
                4, DATE '2026-09-07', 6, NULL,
                'virtual',
                'Por cada uno de los módulos, se tendrán sesiones sincrónicas mediante la '
                'plataforma ZOOM (Lunes, miércoles y viernes de 19:00 a 22:00) La cual en '
                'promedio dura 3 semanas y luego se tendrá una semana de descanso antes de '
                'iniciar el siguiente módulo. A lo largo del Diplomado, se contará con el apoyo '
                'de la plataforma LMS - Moodle, donde se encontrarán los contenidos académicos '
                'tanto obligatorios como complementarios de cada módulo.',
                'Lunes, miércoles y viernes de 19:00 a 22:00',
                E'El objetivo general es desarrollar competencias a través de conocimientos '
                'teóricos y prácticos necesarios para analizar, interpretar y gestionar grandes '
                'volúmenes de datos a través de softwares de última tendencia.\n\n'
                'Objetivos específicos:\n'
                '1. Desarrollar habilidades para la manipulación y limpieza de datos en Excel.\n'
                '2. Dominar técnicas estadísticas con Python para el análisis exploratorio, '
                'inferencial y predictivo de datos.\n'
                '3. Dominar las habilidades en el manejo de grandes bases de datos con SQL para '
                'el análisis de datos.\n'
                '4. Aplicar Power BI para la visualización y comunicación efectiva de resultados '
                'analíticos.\n'
                '5. Comprender los fundamentos del Machine Learning y su aplicación en el '
                'análisis de datos con Python y R Studio.\n'
                '6. Ser capaz de aplicar las herramientas y técnicas aprendidas a problemas '
                'reales de análisis de datos en diversos ámbitos.',
                E'El postulante podrá:\n'
                '1. Dominar Excel avanzado para realizar análisis estadísticos complejos.\n'
                '2. Utilizar Python para manipular, analizar y modelar datos, aplicando técnicas '
                'estadísticas.\n'
                '3. Escribir consultas SQL para extraer y transformar datos de bases de datos '
                'relacionales.\n'
                '4. Aplicar Power BI para crear visualizaciones de datos impactantes y reportes '
                'interactivos.\n'
                '5. Aplicar herramientas de minería de datos a través de diferentes técnicas de '
                'Machine Learning.\n'
                '6. Identificar las oportunidades y desafíos del análisis de datos en las '
                'organizaciones.\n'
                '7. Seleccionar las herramientas y técnicas de análisis de datos adecuadas para '
                'cada problema.\n'
                '8. Interpretar y comunicar los resultados del análisis de datos de manera clara '
                'y concisa.\n'
                '9. Desarrollar un portafolio de proyectos de análisis de datos que demuestren '
                'sus habilidades.',
                4500.00, 1000.00, 5, 700.00
            ),
            (
                'AR',
                'Diplomado en Automatización y Robótica Industrial',
                3, DATE '2026-09-11', 6, NULL,
                'híbrida',
                'Híbrido (teórico virtual y prácticas presenciales). De los módulos 1 al 4 se '
                'tendrán 7 sesiones las cuales 4 serán los días viernes, virtuales sincrónicas '
                'mediante la plataforma ZOOM (19:30 a 22:30) y las sesiones prácticas serán '
                'presenciales los días sábados de 08:45 a 11:45 a lo largo de 3-4 semanas. El '
                'módulo 5 cuenta con 8 sesiones por el contenido práctico, que sigue los mismos '
                'horarios. A lo largo del Diplomado, se contará con el apoyo de la plataforma '
                'Moodle, donde se encontrarán los contenidos académicos tanto obligatorios como '
                'complementarios de cada módulo.',
                'Viernes de 19:30 a 22:30 (virtual, ZOOM); sábados de 08:45 a 11:45 '
                '(prácticas presenciales)',
                E'Nuestro objetivo es el de formar profesionales con conocimiento y criterio para '
                'diseñar, implementar y gestionar sistemas de automatización y robótica '
                'industrial, proporcionando una formación integral y práctica que les permita '
                'abordar y resolver desafíos tecnológicos en el entorno industrial boliviano, y '
                'contribuir al proceso de modernización en las industrias locales.\n\n'
                'Objetivos específicos:\n'
                '1. Proveer conocimientos sobre instrumentación y los sensores en la industria '
                'boliviana, enfatizando su aplicación práctica.\n'
                '2. Formar competencias en sistemas de control electroneumático adaptados a las '
                'necesidades industriales actuales.\n'
                '3. Programar, configurar y gestionar sistemas de PLC, SCADA y HMI para '
                'optimizar procesos industriales.\n'
                '4. Desarrollar habilidades prácticas en la operación y manejo de manipuladores '
                'robóticos en entornos industriales, promoviendo la automatización eficiente.\n'
                '5. Integrar los conocimientos adquiridos en sistemas de control y automatización '
                'como herramientas clave para la mejora de procesos productivos y la '
                'competitividad empresarial.',
                'De manera general, el titulado tendrá la capacidad para seleccionar, instalar y '
                'calibrar equipos de medición y control en sistemas automatizados. Además de '
                'competencias en el diseño y aplicación de: Sistemas de control neumático y '
                'electroneumático; Controladores Lógicos Programables (PLC) para crear secuencias '
                'de control y solucionar problemas; Sistemas SCADA y HMI, para la supervisión y '
                'control de procesos industriales; Programación y operación de manipuladores '
                'robóticos. No solo será capaz de entender su funcionamiento sino también, '
                'integrarlos en sistemas automatizados, y resolver problemas técnicos '
                'relacionados con la robótica industrial. Además, el titulado, tendrá los '
                'conocimientos necesarios para la automatización de sistemas integrados y la '
                'resolución de problemas técnicos en el ámbito industrial.',
                4800.00, 800.00, 4, 1000.00
            )
        ) AS p(codigo, nombre, version, inicio, meses, horas, modalidad,
               descripcion_modalidad, horario, objetivo, perfil_egreso,
               precio, matricula, cuotas, monto_cuota)
    LOOP
        INSERT INTO programas (nombre, tipo, sede, departamento_id, carrera_id)
        VALUES (version_programa.nombre, 'diplomado', 'Cochabamba', id_departamento, id_carrera)
        RETURNING id INTO id_programa;

        INSERT INTO convocatorias (
            programa_id, numero_version, objetivo, perfil_egreso, horas_academicas,
            modalidad, descripcion_modalidad, duracion_meses,
            fecha_inicio_programada, horario_general, estado_oferta
        )
        VALUES (
            id_programa, version_programa.version, version_programa.objetivo, version_programa.perfil_egreso,
            version_programa.horas, version_programa.modalidad, version_programa.descripcion_modalidad,
            version_programa.meses, version_programa.inicio, version_programa.horario, 'en_curso'
        )
        RETURNING id INTO id_convocatoria;

        INSERT INTO planes_pago (
            convocatoria_id, nombre, monto_total, pago_inicial,
            requiere_pago_inicial_para_inscripcion, cantidad_cuotas, monto_cuota
        )
        VALUES (
            id_convocatoria, 'Al crédito', version_programa.precio, version_programa.matricula,
            true, version_programa.cuotas, version_programa.monto_cuota
        );

        -- --- Módulos ----------------------------------------------------------------
        -- descripcion: los temas del PDF separados por «; ». SIG no detalla temas.
        INSERT INTO modulos (convocatoria_id, orden, nombre, tipo, descripcion)
        SELECT id_convocatoria, m.orden, m.nombre, m.tipo, m.descripcion
        FROM (VALUES
            ('SIG', 1, 'Introducción a los Sistemas de Gestión', 'modulo', NULL),
            ('SIG', 2, 'Sistemas de Gestión de Calidad', 'modulo', NULL),
            ('SIG', 3, 'Sistemas de Gestión de Seguridad y Salud Ocupacional', 'modulo', NULL),
            ('SIG', 4, 'Sistemas de Gestión de Medio Ambiente', 'modulo', NULL),
            ('SIG', 5, 'Gestión del Cambio y Cultura Organizacional', 'modulo', NULL),
            ('SIG', 6, 'Auditoría de Sistemas Integrados de Gestión', 'modulo', NULL),

            ('CD', 1, 'Excel Aplicado a la Ciencia de Datos', 'modulo',
             'Introducción a Excel para Ciencia de Datos; Importación y exportación de datos; '
             'Análisis de datos; Tablas Dinámicas; Gestión de formularios; Complementos de '
             'Excel; Introducción a Macros'),
            ('CD', 2, 'Introducción a la programación con Python', 'modulo',
             'Variables y expresiones; Manipulación de Datos con Pandas; Limpieza y '
             'preprocesamiento de datos; Imputación de datos; Casos perdidos y outliers; '
             'Operaciones básicas con DataFrames'),
            ('CD', 3, 'Estadística y Análisis de Datos en Python', 'modulo',
             'Estadística Descriptiva; Estadística Inferencial; Estadística Paramétrica; '
             'Estadística No Paramétrica'),
            ('CD', 4, 'Diseño y Gestión de Bases de Datos con SQL', 'modulo',
             'Fundamentos sobre el lenguaje Estándar SQL; Manejo de tablas y relaciones en '
             'SQL; Normalización de tablas; Administración de Usuarios, Roles y Privilegios en '
             'una Base de datos; Cómo realizar Backups'),
            ('CD', 5, 'Inteligencia de negocios con Power BI', 'modulo',
             'Explorando el entorno de Power BI: Interfaz y funcionalidades principales; '
             'Transformación y limpieza de datos con Power Query; Creación y elaboración de '
             'Dashboards'),
            ('CD', 6, 'Minería de datos aplicando Machine Learning', 'modulo',
             'Técnicas y herramientas de Machine Learning; Aprendizaje Supervisado; '
             'Aprendizaje No Supervisado'),
            ('CD', 7, 'Taller para la elaboración de la monografía', 'trabajo_final',
             'Elaboración y guía sobre una monografía para la titulación del diplomado'),

            ('AR', 1, 'Instrumentación Industrial', 'modulo',
             'Introducción a la instrumentación industrial; Seguridad Industrial; Exactitud, '
             'precisión y errores de medición; Calibración; Especificaciones técnicas de '
             'instrumentación; Simbología ISA; Medición de temperatura, presión, nivel, flujo; '
             'Elementos finales de control'),
            ('AR', 2, 'Electroneumática aplicada a la automatización', 'modulo',
             'Fundamentos de la neumática; Red de distribución de aire comprimido; Simbología '
             'ISO-12-19 – CETOP, UNE 101149; Programación de autómatas para la resolución de '
             'tareas sencillas'),
            ('AR', 3, 'Controladores lógicos programables', 'modulo',
             'Características de los PLC; Manejo de señales analógicas; Aplicación de control '
             'ON/OFF; Aplicación de control PID; Protocolo de comunicación Modbus; Aplicación '
             'de comunicación industrial Modbus RTU y TCP con VDF CFW500'),
            ('AR', 4, 'HMI y SCADA para PLC', 'modulo',
             'Comunicación y redes industriales; Descripción/aplicación de las HMI; '
             'Descripción/aplicación de sistemas SCADA'),
            ('AR', 5, 'Robótica Industrial aplicada', 'modulo',
             'Bases de la robótica industrial; Seguridad y mantenimiento industrial en '
             'robótica; Robótica industrial en Bolivia; Robótica industrial ABB; Aplicación '
             'de software de simulación RobotStudio')
        ) AS m(sigla, orden, nombre, tipo, descripcion)
        WHERE m.sigla = version_programa.codigo;

        -- --- Plantel: el docente N dicta el módulo N --------------------------------
        FOR docente IN
            SELECT d.orden, d.nombre_completo, d.grado_academico
            FROM (VALUES
                ('SIG', 1, 'Claudia Alejandra Marañón Rodríguez', 'Maestría'),
                ('SIG', 2, 'Jesús Carmelo Rodríguez Gamarra', 'Maestría'),
                ('SIG', 3, 'Erika Miroslava Bracamonte Gatica', 'Maestría'),
                ('SIG', 4, 'María Alicia López López', 'Maestría'),
                ('SIG', 5, 'Bernardo Mauricio Claure Villarroel', 'Maestría'),
                ('SIG', 6, 'Xavier Rocha Pérez', 'Maestría'),
                ('CD', 1, 'Diego Alfredo Omonte Céspedes', 'Maestría'),
                ('CD', 2, 'Jhonatan Escalera', 'Maestría'),
                ('CD', 3, 'Virginia Mercedes Fernández Daza', 'Maestría'),
                ('CD', 4, 'Ginamaría García Garcés', 'Maestría'),
                ('CD', 5, 'Jorge Buitrago Navarro', 'Doctorado'),
                ('CD', 6, 'Julio Galarza Rosales', 'Maestría'),
                ('AR', 1, 'Diego Robles Saucedo', 'Licenciatura'),
                ('AR', 2, 'Pablo Miguel Montaño Crespo', 'Licenciatura'),
                ('AR', 3, 'Álvaro Montaño Chiara', 'Licenciatura'),
                ('AR', 4, 'Federico Wilson Andia Fernández', 'Licenciatura'),
                ('AR', 5, 'Jesús Pablo Guzmán Churata', 'Licenciatura')
            ) AS d(sigla, orden, nombre_completo, grado_academico)
            WHERE d.sigla = version_programa.codigo
        LOOP
            SELECT m.id INTO STRICT id_modulo
            FROM modulos m
            WHERE m.convocatoria_id = id_convocatoria AND m.orden = docente.orden;

            id_docente := (
                SELECT d.id FROM docentes d
                WHERE d.nombre_completo = docente.nombre_completo
                  AND d.grado_academico = docente.grado_academico
            );
            IF id_docente IS NULL THEN
                INSERT INTO docentes (nombre_completo, grado_academico)
                VALUES (docente.nombre_completo, docente.grado_academico)
                RETURNING id INTO id_docente;
            END IF;

            INSERT INTO modulos_docentes (modulo_id, docente_id)
            VALUES (id_modulo, id_docente);
        END LOOP;
    END LOOP;
END;
$carga$;
