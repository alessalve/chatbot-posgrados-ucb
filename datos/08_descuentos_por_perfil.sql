-- Carga 08: descuentos por perfil, comunes a todos los programas de posgrado.
-- Requiere la migración 14.
--
-- Procedencia: tabla «Pago de inscripciones y descuentos» entregada por la usuaria
-- el 07/12/2026. El pago al contado (8 %) ya está en la carga 05.
--   · Exalumno: la tabla dice 20 % con un ejemplo de Bs 4500 sobre 5000 (que sería
--     10 %). La usuaria confirmó el 20 %: el ejemplo estaba mal.
--   · Corporativo: el mínimo de 5 personas va en minimo_personas; las condiciones
--     guardan lo que agrega la nota de la tabla (con más personas, puede ser mayor).
--   · Los tres se suman al descuento del pago al contado (decisión del 07/12/2026).

DO $carga$
BEGIN
    IF EXISTS (SELECT 1 FROM descuentos WHERE NOT por_pago_al_contado) THEN
        RAISE EXCEPTION 'Ya hay descuentos por perfil cargados. Revisa la carga anterior.';
    END IF;

    INSERT INTO descuentos (
        tipo_descuento, perfil, porcentaje, es_grupal, minimo_personas,
        acumulable_con_contado, condiciones
    )
    VALUES
        ('Descuento corporativo', 'corporativo', 10.00, true, 5, true,
         'Las personas deben ser de la misma empresa. Si son más de 5, el porcentaje '
         'puede ser mayor.'),
        ('Descuento docente/administrativo UCB', 'personal_ucb', 20.00, false, NULL, true, NULL),
        ('Descuento exalumno', 'alumni', 20.00, false, NULL, true, NULL);
END;
$carga$;
