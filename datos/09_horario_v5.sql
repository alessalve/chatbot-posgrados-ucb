-- Carga 09: horario de clases de la V5 de Ciberseguridad de Desarrollo y Operaciones.
--
-- Procedencia: dato entregado por la usuaria el 08/12/2026 (19:00-22:00, lunes y
-- miércoles). Se escribe con el mismo formato que los horarios de las otras versiones.

DO $carga$
DECLARE
    actualizadas integer;
BEGIN
    UPDATE convocatorias c
    SET horario_general = 'Lunes y miércoles de 19:00 a 22:00'
    FROM programas p
    WHERE p.id = c.programa_id
      AND p.nombre = 'Diplomado en Ciberseguridad de Desarrollo y Operaciones'
      AND c.numero_version = 5
      AND c.horario_general IS NULL;
    GET DIAGNOSTICS actualizadas = ROW_COUNT;

    IF actualizadas <> 1 THEN
        RAISE EXCEPTION 'Se esperaba actualizar el horario de una versión (la V5) y se actualizaron %.',
            actualizadas;
    END IF;
END;
$carga$;
