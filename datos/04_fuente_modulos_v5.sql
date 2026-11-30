-- Carga 04: procedencia de los módulos de la V5 de Ciberseguridad.
-- Los módulos se cargaron (carga 01) antes de que existiera la tabla fuentes.
-- Su contenido proviene del proyecto académico de la versión.

DO $carga$
DECLARE
    id_convocatoria bigint;
    id_fuente bigint;
BEGIN
    SELECT c.id INTO STRICT id_convocatoria
    FROM convocatorias c
    JOIN programas p ON p.id = c.programa_id
    WHERE p.nombre = 'Diplomado en Ciberseguridad de Desarrollo y Operaciones'
      AND p.sede = 'Cochabamba'
      AND c.numero_version = 5;

    IF EXISTS (SELECT 1 FROM modulos WHERE convocatoria_id = id_convocatoria AND fuente_id IS NOT NULL) THEN
        RAISE EXCEPTION 'Los módulos de la V5 ya tienen fuente.';
    END IF;

    -- La fecha exacta de recepción no consta; se usa la de su incorporación al repositorio.
    INSERT INTO fuentes (descripcion, proporcionada_por, recibida_en)
    VALUES (
        'Proyecto académico del Diplomado en Ciberseguridad de Desarrollo y Operaciones, '
        || '5.ª versión (septiembre de 2026)',
        'docente encargada del programa',
        DATE '2026-11-22'
    )
    RETURNING id INTO id_fuente;

    UPDATE modulos SET fuente_id = id_fuente WHERE convocatoria_id = id_convocatoria;
END
$carga$;
