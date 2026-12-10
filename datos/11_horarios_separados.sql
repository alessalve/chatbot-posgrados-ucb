-- Carga 11: el horario va en la parte de horarios del programa (08/12/2026).
--
-- En Ciencia de Datos y en Automatización y Robótica, el texto de la modalidad del
-- brochure trae el horario. Se separa sin cambiar ni resumir el texto: las oraciones
-- que hablan de sesiones y horas pasan a horario_general tal como están, y la
-- descripción de la modalidad conserva el resto.
-- SIG y la V5 ya tenían el horario aparte.

DO $carga$
DECLARE
    corte constant text := 'A lo largo del Diplomado';
    inicio_ar constant text := 'Híbrido (teórico virtual y prácticas presenciales). ';
    actualizadas integer;
BEGIN
    -- Ciencia de Datos: «Por cada uno de los módulos, se tendrán sesiones sincrónicas
    -- mediante la plataforma ZOOM (Lunes, miércoles y viernes de 19:00 a 22:00) …»
    UPDATE convocatorias c
    SET horario_general = btrim(left(c.descripcion_modalidad, position(corte IN c.descripcion_modalidad) - 1)),
        descripcion_modalidad = substr(c.descripcion_modalidad, position(corte IN c.descripcion_modalidad))
    FROM programas p
    WHERE p.id = c.programa_id
      AND p.nombre = 'Diplomado en Ciencia de Datos y Machine Learning'
      AND c.numero_version = 4
      AND c.descripcion_modalidad LIKE 'Por cada uno de los módulos%'
      AND position(corte IN c.descripcion_modalidad) > 0;
    GET DIAGNOSTICS actualizadas = ROW_COUNT;
    IF actualizadas <> 1 THEN
        RAISE EXCEPTION 'Ciencia de Datos: se esperaba separar una versión y se separaron %.', actualizadas;
    END IF;

    -- Automatización y Robótica: «De los módulos 1 al 4 se tendrán 7 sesiones … que
    -- sigue los mismos horarios.» pasa al horario; la descripción queda con la primera
    -- oración y la del apoyo de Moodle.
    UPDATE convocatorias c
    SET horario_general = btrim(substr(
            c.descripcion_modalidad,
            length(inicio_ar) + 1,
            position(corte IN c.descripcion_modalidad) - length(inicio_ar) - 1)),
        descripcion_modalidad = inicio_ar || substr(c.descripcion_modalidad, position(corte IN c.descripcion_modalidad))
    FROM programas p
    WHERE p.id = c.programa_id
      AND p.nombre = 'Diplomado en Automatización y Robótica Industrial'
      AND c.numero_version = 3
      AND left(c.descripcion_modalidad, length(inicio_ar)) = inicio_ar
      AND position(corte IN c.descripcion_modalidad) > 0;
    GET DIAGNOSTICS actualizadas = ROW_COUNT;
    IF actualizadas <> 1 THEN
        RAISE EXCEPTION 'Automatización y Robótica: se esperaba separar una versión y se separaron %.', actualizadas;
    END IF;
END;
$carga$;
