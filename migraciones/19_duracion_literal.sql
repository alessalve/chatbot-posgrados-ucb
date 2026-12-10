-- 19: la duración del programa se guarda tal como se publica.
--
-- Decisión de la usuaria del 09/12/2026: la duración se informa como la publica cada
-- programa («6 meses», «8 semestres», «18 meses, sin incluir la elaboración de la
-- tesis»), y el chat la responde aunque no haya fecha de inicio. Un número de meses no
-- puede guardar esas formas.

ALTER TABLE convocatorias
    ADD COLUMN duracion text CONSTRAINT convocatorias_duracion_check CHECK (btrim(duracion) <> '');

UPDATE convocatorias
SET duracion = duracion_meses || CASE WHEN duracion_meses = 1 THEN ' mes' ELSE ' meses' END
WHERE duracion_meses IS NOT NULL;

ALTER TABLE convocatorias DROP COLUMN duracion_meses;

COMMENT ON COLUMN convocatorias.duracion IS
    'Opcional. Tal como se publica: «6 meses», «8 semestres», «18 meses, sin incluir la tesis».';
