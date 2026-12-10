-- Carga 07: objetivo, perfil de egreso, horas y duración de la V5 de Ciberseguridad.
-- Requiere la migración 13, que reemplazó `resumen` y `aprendizajes` por estas columnas.
--
-- Procedencia: proyecto académico del Diplomado en Ciberseguridad de Desarrollo y
-- Operaciones, 5.ª versión (septiembre de 2026): «Propósito General», «Propósitos
-- Específicos» y «Perfil del Graduado», copiados tal como están.
-- Horas: 880, el total del cuadro de carga horaria (la estructura curricular dice
-- 840; se eligió 880 el 03/12/2026). Duración: 6 meses.

DO $carga$
DECLARE
    filas integer;
BEGIN
    UPDATE convocatorias c
    SET objetivo =
            E'Formar profesionales con habilidades y conocimientos en ciberseguridad de '
            'desarrollo y operaciones para proteger sistemas informáticos y cubrir la demanda '
            'de desarrollo del software seguro en el ciclo de vida de desarrollo de software.\n\n'
            'Objetivos específicos:\n'
            '1. Implementar medidas de seguridad en el ciclo de vida del desarrollo de '
            'software, incluyendo la planificación de ciberseguridad, el diseño seguro, la '
            'codificación segura y la revisión de código a través de la integración y entrega '
            'continua.\n'
            '2. Aplicar técnicas y herramientas de seguridad para monitorear y analizar la '
            'seguridad de los sistemas, centro de datos y seguridad en la nube, incluyendo '
            'pruebas de penetración, y detección de incidentes.\n'
            '3. Diseñar y desarrollar estrategias de gestión de riesgos, esto incluye la '
            'identificación y evaluación de riesgos, aplicando de medidas de seguridad '
            'adecuadas.\n'
            '4. Establecer a través de la integración continua procedimientos automatizados '
            'de pentesting y análisis de código estáticos para el proceso de desarrollo de '
            'software seguro.',
        perfil_egreso =
            E'Las competencias del profesional con grado de diplomado están relacionadas con '
            'la ciberseguridad, el desarrollo de software seguro, análisis de vulnerabilidades '
            'en el software y la automatización de pruebas de seguridad.\n'
            'Las competencias genéricas que el participante desarrollará son las siguientes:\n'
            '• Integración de la seguridad en el ciclo de vida del desarrollo de software. Los '
            'profesionales del diplomado en ciberseguridad de desarrollo y operaciones deben '
            'tener la capacidad de integrar la seguridad en todo el ciclo de vida del '
            'desarrollo de software, desde el diseño hasta la implementación y el '
            'mantenimiento. Esto implica el uso de herramientas y prácticas de seguridad para '
            'identificar y corregir vulnerabilidades de seguridad durante el proceso de '
            'desarrollo.\n'
            '• Automatización de pruebas de seguridad. Los profesionales del diplomado en '
            'ciberseguridad de desarrollo y operaciones deben ser capaces de automatizar '
            'pruebas de seguridad, incluyendo pruebas de pentesting. Esto implica la '
            'comprensión de herramientas y técnicas de automatización de pruebas de '
            'seguridad, así como la capacidad de interpretar los resultados de las pruebas y '
            'tomar medidas para corregir las vulnerabilidades identificadas.\n'
            '• Desarrollo de soluciones innovadoras para problemas de ciberseguridad '
            'considerando todo el ciclo de vida de desarrollo de software que implica el '
            'diseño, implementación y despliegue de aplicaciones sobre la base de modelos y '
            'arquitecturas de seguridad, para mejorar la calidad de productos y aplicaciones '
            'de software.\n'
            '• Fortalecimiento de habilidades y técnicas: Los participantes aprenderán a '
            'identificar y mitigar amenazas cibernéticas, mejorando su capacidad para proteger '
            'sistemas corporativos de ataques.\n'
            '• Integración de DevSecOps: El diplomado enseña a aplicar medidas de seguridad '
            'desde el inicio del desarrollo, permitiendo una detección temprana de '
            'vulnerabilidades y asegurando un software más seguro.\n'
            '• Incremento de la Resiliencia Organizacional: Las organizaciones ganan en '
            'capacidad de respuesta y recuperación ante incidentes, gracias a empleados '
            'capacitados para detectar riesgos y crear estrategias de mitigación.',
        horas_academicas = 880,
        duracion_meses = 6
    FROM programas p
    WHERE p.id = c.programa_id
      AND p.nombre = 'Diplomado en Ciberseguridad de Desarrollo y Operaciones'
      AND p.sede = 'Cochabamba'
      AND c.numero_version = 5
      AND c.objetivo IS NULL;
    GET DIAGNOSTICS filas = ROW_COUNT;
    IF filas <> 1 THEN
        RAISE EXCEPTION 'No se encontró la V5 de Ciberseguridad sin objetivo cargado.';
    END IF;
END;
$carga$;
