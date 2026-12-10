-- 16: los módulos quedan sin fechas propias y con descripción opcional.
--
-- Decisión de la usuaria del 09/12/2026:
--   · Las fechas por módulo (inicio, fin y días de clase) no se publican en todos los
--     programas: se quitan. Las fechas del programa siguen en convocatorias.
--   · La descripción del módulo no es obligatoria (ya admitía NULL desde la 01).
--     El chat solo responde preguntas de contenido con los módulos que la tienen;
--     si el programa no tiene descripciones, entrega el contacto académico.

ALTER TABLE modulos
    DROP COLUMN fecha_inicio_programada,
    DROP COLUMN fecha_fin_programada,
    DROP COLUMN fechas_clase_programadas;

-- Una descripción vacía se guarda como NULL: así «sin descripción» tiene una sola forma.
UPDATE modulos SET descripcion = NULL WHERE btrim(descripcion) = '';
ALTER TABLE modulos
    ADD CONSTRAINT modulos_descripcion_no_vacia CHECK (btrim(descripcion) <> '');

COMMENT ON COLUMN modulos.descripcion IS
    'Opcional. Las preguntas de contenido del chat se responden solo con las descripciones.';
