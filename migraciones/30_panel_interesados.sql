-- 30. Panel, etapa 7: interesados, inscripciones y planillas.
--
-- 1. Decisión del 12/12/2026: el responsable académico tiene las mismas funciones que
--    el coordinador sobre las personas de los programas de su alcance (editar sus
--    datos, descargar y subir la planilla, y en la etapa 8 mandar el enlace del grupo).
--    El alcance lo sigue limitando la vista alcance_programas (migración 23).
-- 2. reporte_seguimiento: se agregan AL FINAL (CREATE OR REPLACE VIEW solo permite
--    eso) las columnas que el panel necesita para editar una fila y reimportar la
--    planilla sin pisar cambios: la convocatoria o el programa futuro, el interés con su
--    revisión y sus notas, y la inscripción vigente con su perfil.

-- 1. Permisos del responsable académico ---------------------------------------------

INSERT INTO roles_permisos (rol_id, permiso_id)
SELECT r.id, p.id
FROM roles r
JOIN permisos p ON p.codigo IN ('editar_interesados', 'importar_planillas', 'enviar_invitaciones')
WHERE r.codigo = 'responsable_academico'
ON CONFLICT DO NOTHING;

-- 2. Reporte de seguimiento con lo que el panel edita ---------------------------------

CREATE OR REPLACE VIEW reporte_seguimiento AS
WITH personas AS (
    SELECT interesado_id, convocatoria_id, NULL::bigint AS programa_futuro_id
    FROM intereses WHERE convocatoria_id IS NOT NULL
    UNION
    SELECT interesado_id, convocatoria_id, NULL FROM inscripciones
    UNION
    SELECT interesado_id, NULL, programa_futuro_id
    FROM intereses WHERE programa_futuro_id IS NOT NULL
)
SELECT
    i.id                AS interesado_id,
    i.revision          AS revision_interesado,
    i.nombres,
    i.apellidos,
    i.telefono,
    i.correo,
    i.pais,
    i.departamento_residencia,
    i.lugar_titulacion,
    pr.id               AS programa_id,
    pr.nombre           AS programa,
    c.numero_version,
    CASE WHEN x.convocatoria_id IS NULL THEN 'futura' ELSE 'actual' END AS interes_en,
    pp.nombre           AS perfil,
    it.estado           AS estado_interes,
    CASE WHEN x.convocatoria_id IS NULL THEN 'no_aplica'
         WHEN ins.id IS NULL           THEN 'sin_confirmar'
         WHEN ins.retirada_en IS NULL  THEN 'confirmada'
         ELSE 'retirada'
    END                 AS estado_inscripcion,
    it.creado_en        AS interes_registrado_en,
    ins.confirmado_en,
    -- Nuevas (migración 30):
    x.convocatoria_id,
    x.programa_futuro_id,
    it.id               AS interes_id,
    it.revision         AS revision_interes,
    it.notas,
    it.perfil_id        AS perfil_interes_id,
    CASE WHEN ins.retirada_en IS NULL THEN ins.id END        AS inscripcion_id,
    CASE WHEN ins.retirada_en IS NULL THEN ins.perfil_id END AS perfil_inscripcion_id
FROM personas x
JOIN interesados i        ON i.id = x.interesado_id
LEFT JOIN convocatorias c ON c.id = x.convocatoria_id
JOIN programas pr         ON pr.id = coalesce(c.programa_id, x.programa_futuro_id)
LEFT JOIN intereses it    ON it.interesado_id = x.interesado_id
                         AND (it.convocatoria_id = x.convocatoria_id
                              OR it.programa_futuro_id = x.programa_futuro_id)
-- Si la persona se retiró y volvió a inscribirse, cuenta la inscripción vigente.
LEFT JOIN LATERAL (
    SELECT s.id, s.perfil_id, s.confirmado_en, s.retirada_en
    FROM inscripciones s
    WHERE s.interesado_id = x.interesado_id AND s.convocatoria_id = x.convocatoria_id
    ORDER BY s.retirada_en IS NULL DESC, s.confirmado_en DESC
    LIMIT 1
) ins ON true
LEFT JOIN perfiles_postulante pp ON pp.id = coalesce(ins.perfil_id, it.perfil_id);
