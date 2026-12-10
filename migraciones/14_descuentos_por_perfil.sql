-- 14: perfil del personal de la UCB y descuentos que se suman al pago al contado.
--
-- Tabla «Pago de inscripciones y descuentos» entregada por la usuaria el 07/12/2026:
--   regular, pago al contado o pronto pago (8 %), corporativo (10 %, desde 5
--   personas), docente/administrativo UCB (20 %) y exalumno (20 %).
-- Decisiones del mismo día:
--   · Valen para todos los programas de posgrado.
--   · Un descuento por perfil se suma al 8 % del pago al contado.
--   · El chat informa el porcentaje; el monto final lo confirma el coordinador.
-- La migración de titulación (guía y contactos) pasa a ser la 15.

-- Los docentes y administrativos de la UCB no entraban en ningún perfil: alumni es
-- quien egresó de la UCB, y externo, quien no tiene relación con ella.
INSERT INTO perfiles_postulante (codigo, nombre, descripcion, orden)
VALUES (
    'personal_ucb', 'Docente o administrativo UCB',
    'Docente o personal administrativo de la Universidad Católica Boliviana.', 5
);

-- Si el descuento se puede sumar al del pago al contado. La regla del contado no
-- se suma consigo misma.
ALTER TABLE descuentos
    ADD COLUMN acumulable_con_contado boolean NOT NULL DEFAULT false,
    ADD CONSTRAINT descuentos_contado_no_se_acumula_consigo
        CHECK (NOT (por_pago_al_contado AND acumulable_con_contado));
