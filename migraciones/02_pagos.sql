CREATE TABLE planes_pago (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    convocatoria_id bigint NOT NULL REFERENCES convocatorias (id),
    nombre text NOT NULL,
    moneda text NOT NULL DEFAULT 'BOB',
    monto_total numeric(12, 2) NOT NULL CHECK (monto_total > 0),
    pago_inicial numeric(12, 2) NOT NULL CHECK (pago_inicial >= 0),
    requiere_pago_inicial_para_inscripcion boolean NOT NULL DEFAULT false,
    cantidad_cuotas integer NOT NULL CHECK (cantidad_cuotas >= 0),
    monto_cuota numeric(12, 2),
    condiciones text,
    UNIQUE (convocatoria_id, nombre),
    CHECK (NOT requiere_pago_inicial_para_inscripcion OR pago_inicial > 0),
    CHECK (
        (cantidad_cuotas = 0 AND monto_cuota IS NULL)
        OR
        (cantidad_cuotas > 0 AND monto_cuota IS NOT NULL AND monto_cuota > 0)
    ),
    CHECK (
        monto_total = pago_inicial + cantidad_cuotas * COALESCE(monto_cuota, 0)
    )
);

CREATE TABLE medios_pago (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    convocatoria_id bigint NOT NULL REFERENCES convocatorias (id),
    tipo text NOT NULL CHECK (tipo IN ('cuenta_bancaria', 'qr')),
    banco text,
    tipo_cuenta text,
    numero_cuenta text,
    titular text,
    nit text,
    permite_deposito boolean NOT NULL DEFAULT false,
    permite_transferencia boolean NOT NULL DEFAULT false,
    referencia_qr text,
    vigente_desde date,
    vigente_hasta date,
    habilitado boolean NOT NULL DEFAULT false,
    CHECK (vigente_hasta >= vigente_desde),
    CHECK (
        (
            tipo = 'cuenta_bancaria'
            AND banco IS NOT NULL
            AND tipo_cuenta IS NOT NULL
            AND numero_cuenta IS NOT NULL
            AND titular IS NOT NULL
            AND (permite_deposito OR permite_transferencia)
            AND referencia_qr IS NULL
        )
        OR
        (
            tipo = 'qr'
            AND referencia_qr IS NOT NULL
            AND banco IS NULL
            AND tipo_cuenta IS NULL
            AND numero_cuenta IS NULL
            AND titular IS NULL
            AND nit IS NULL
            AND NOT permite_deposito
            AND NOT permite_transferencia
        )
    )
);