-- 17: requisitos de inscripción por tipo de programa.
--
-- Decisión de la usuaria del 09/12/2026, al revisar un doctorado y una maestría de otro
-- departamento: un doctorado pide documentos que un diplomado no pide (plan de
-- investigación, título de maestría, certificado de nacimiento…). Hasta ahora la lista
-- de requisitos era una sola para todos los programas.
--
-- Misma regla que los pasos de inscripción (migración 15): un requisito sin tipo vale
-- para cualquier programa; si el tipo de programa tiene requisitos propios, se usan
-- solo esos.

ALTER TABLE requisitos_documentos
    ADD COLUMN tipo_programa text REFERENCES tipos_programa (codigo);

COMMENT ON COLUMN requisitos_documentos.tipo_programa IS
    'Vacío: vale para todos los programas. Si un tipo tiene requisitos propios, se usan solo esos.';
