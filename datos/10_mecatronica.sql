-- Carga 10: el Diplomado en Automatización y Robótica Industrial es de la carrera de
-- Ingeniería Mecatrónica, no de Industrial (corrección de la usuaria, 08/12/2026).
-- Su responsable académica es Gabriela Muñoz Pacheco. El teléfono va en
-- datos/locales/contactos.sql, como los demás.
-- Mecatrónica se registra en el mismo departamento (Ingeniería y Ciencias Exactas).

DO $carga$
DECLARE
    id_departamento bigint;
    id_carrera bigint;
    movidos integer;
BEGIN
    SELECT id INTO STRICT id_departamento
    FROM departamentos WHERE nombre = 'Ingeniería y Ciencias Exactas';

    INSERT INTO carreras (departamento_id, nombre, responsable_academico_nombre)
    VALUES (id_departamento, 'Ingeniería Mecatrónica', 'Gabriela Muñoz Pacheco')
    RETURNING id INTO id_carrera;

    UPDATE programas
    SET carrera_id = id_carrera
    WHERE nombre = 'Diplomado en Automatización y Robótica Industrial'
      AND departamento_id = id_departamento;
    GET DIAGNOSTICS movidos = ROW_COUNT;

    IF movidos <> 1 THEN
        RAISE EXCEPTION 'Se esperaba mover un programa (Automatización y Robótica) y se movieron %.', movidos;
    END IF;
END;
$carga$;
