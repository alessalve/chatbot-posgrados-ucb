-- 21: primera migración de la auditoría del modelo de datos (10/12/2026): limpieza.
--
-- Se eliminan cuatro tablas que el modelo ya no necesita (decisiones de la usuaria
-- del 10/12/2026):
--
-- - consultas_pendientes: el chat responde o entrega el contacto de quien atiende el
--   programa; no deja consultas «sin responder» en la base. Si la persona deja sus
--   datos, queda registrada en interesados (y, si eligió un programa, en intereses).
--   Tenía 3 filas de prueba de la conversación local; no se conservan.
-- - reglas_generales: el código del chat nunca la leyó. Su única fila (carga 03) dice
--   que el diploma académico se puede tramitar en cualquier sede de la UCB; el texto
--   queda en la carga 03. Si se quiere que el chat lo responda, irá como paso de
--   inscripción o de titulación, que sí se leen.
-- - importaciones_planilla e importaciones_detalle: una importación es una operación,
--   no un dato. El panel mostrará el resultado en pantalla; importar dos veces no
--   duplica personas porque interesados.telefono es único. Sin filas.
--
-- migraciones_aplicadas NO se toca aquí: la mueve scripts/migrar.py al esquema
-- «mantenimiento», porque es la tabla con la que el propio script lleva la cuenta.

DROP TABLE consultas_pendientes;
DROP TABLE reglas_generales;
DROP TABLE importaciones_detalle;
DROP TABLE importaciones_planilla;
