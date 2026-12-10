-- Carga 05: configuración institucional (vale para todos los programas).
-- Requiere la migración 13.
--
-- Procedencia:
--   · Requisitos de inscripción y enlace de las Normas Específicas de Postgrado:
--     brochure del Diplomado en Sistemas Integrados de Gestión de Calidad, Seguridad
--     y Medio Ambiente (4.ª versión), recibido el 30/11/2026. Es la lista más
--     completa de los tres brochures de Ingeniería Industrial. Que el diploma y el
--     documento de identidad son indispensables lo dice ese brochure.
--   · Pago al contado con 8 % de descuento, antes del primer día de clases: brochures
--     de Ciencia de Datos (v4) y Automatización y Robótica (v3); coincide con el
--     «Pronto pago» de la V5 de Ciberseguridad (confirmado por la usuaria el 03/12/2026).
--   · Coordinador de consultas del departamento y responsable académica de Sistemas:
--     datos de la usuaria (03/12/2026). Sus teléfonos NO van aquí: se cargan en local.

DO $carga$
DECLARE
    filas integer;
BEGIN
    IF EXISTS (SELECT 1 FROM requisitos_documentos) THEN
        RAISE EXCEPTION 'Los requisitos de inscripción ya están cargados.';
    END IF;

    -- Requisitos de inscripción, comunes a todos los programas.
    INSERT INTO requisitos_documentos (documento, detalle, indispensable)
    VALUES
        ('Formulario digital de inscripción, debidamente llenado', NULL, false),
        ('Normas Específicas de Postgrado, debidamente firmadas', NULL, false),
        ('Diploma Académico o Título en Provisión Nacional', 'Escaneado en formato PDF', true),
        ('Documento de identidad', 'Escaneado en formato PDF', true),
        ('Comprobante del depósito correspondiente al pago inicial o del pago total del programa',
         NULL, false);

    -- Documento que la persona descarga, firma y entrega.
    INSERT INTO enlaces (convocatoria_id, tipo, url, descripcion)
    VALUES (
        NULL, 'normas_posgrado',
        'https://cba.ucb.edu.bo/wp-content/uploads/2024/06/0-Normas-del-programa-a-firmar-por-el-alumno-Version-24-de-junio-2014.pdf',
        'Normas Específicas de Postgrado, para firmar'
    );

    -- Regla general del pago al contado: todos los perfiles y todos los programas.
    INSERT INTO descuentos (tipo_descuento, perfil, porcentaje, por_pago_al_contado, condiciones)
    VALUES (
        'Pago al contado', NULL, 8.00, true,
        'El pago debe ser realizado antes del primer día de clases.'
    );

    -- Contactos (solo los nombres).
    UPDATE departamentos
    SET coordinador_nombre = 'Willman García'
    WHERE nombre = 'Ingeniería y Ciencias Exactas';
    GET DIAGNOSTICS filas = ROW_COUNT;
    IF filas <> 1 THEN
        RAISE EXCEPTION 'No se encontró el departamento de Ingeniería y Ciencias Exactas.';
    END IF;

    UPDATE carreras
    SET responsable_academico_nombre = 'Yanina Galaburda'
    WHERE nombre = 'Ingeniería de Sistemas';
    GET DIAGNOSTICS filas = ROW_COUNT;
    IF filas <> 1 THEN
        RAISE EXCEPTION 'No se encontró la carrera de Ingeniería de Sistemas.';
    END IF;

    -- Paso 1 de la titulación vía diplomado en Sistemas: quien revisa Taller de Grado 2
    -- es la responsable académica de la carrera, que el chat nombra con {responsable}.
    UPDATE pasos_titulacion_diplomado pt
    SET instruccion = replace(
        pt.instruccion,
        'La docente encargada lo revisará',
        'La responsable académica de la carrera, {responsable}, lo revisará'
    )
    FROM carreras ca
    WHERE ca.id = pt.carrera_id
      AND ca.nombre = 'Ingeniería de Sistemas'
      AND pt.vigente
      AND pt.instruccion LIKE '%La docente encargada lo revisará%';
    GET DIAGNOSTICS filas = ROW_COUNT;
    IF filas <> 1 THEN
        RAISE EXCEPTION 'No se encontró el paso de Taller de Grado 2 de Sistemas.';
    END IF;
END;
$carga$;
