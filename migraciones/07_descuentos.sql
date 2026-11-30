-- 07: descuentos por tipo de persona (perfil de postulante).
--
-- Decidido el 30/11/2026: un descuento tiene un tipo, un porcentaje y se relaciona
-- con el perfil de quien se inscribe; puede ser grupal, con un mínimo de personas.
-- El chatbot informa el porcentaje y sus condiciones, pero no calcula el monto final,
-- porque todavía no está definido sobre qué importe se aplica ni si se combina con
-- pronto pago.
--
-- Alcance (corrección 8 del análisis): una convocatoria, un tipo de programa o todos,
-- nunca convocatoria y tipo a la vez.

CREATE TABLE descuentos (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tipo_descuento text NOT NULL CHECK (btrim(tipo_descuento) <> ''),
    perfil text NOT NULL REFERENCES perfiles_postulante (codigo),
    porcentaje numeric(5, 2) NOT NULL CHECK (porcentaje > 0 AND porcentaje <= 100),
    es_grupal boolean NOT NULL DEFAULT false,
    minimo_personas integer CHECK (minimo_personas >= 2),
    convocatoria_id bigint REFERENCES convocatorias (id),
    tipo_programa text REFERENCES tipos_programa (codigo),
    condiciones text,
    fuente_id bigint REFERENCES fuentes (id),
    vigente boolean NOT NULL DEFAULT true,
    -- El mínimo de personas existe si y solo si el descuento es grupal.
    CONSTRAINT descuentos_grupal_con_minimo CHECK (es_grupal = (minimo_personas IS NOT NULL)),
    CONSTRAINT descuentos_un_solo_alcance CHECK (convocatoria_id IS NULL OR tipo_programa IS NULL)
);

-- Un solo descuento vigente de cada tipo por perfil y alcance.
CREATE UNIQUE INDEX descuentos_vigente_unico
    ON descuentos (convocatoria_id, tipo_programa, perfil, tipo_descuento) NULLS NOT DISTINCT
    WHERE vigente;
