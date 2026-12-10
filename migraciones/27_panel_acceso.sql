-- 27. Acceso del panel: conservar solo huellas, retirar perfiles de la oferta
-- y proteger las ediciones publicadas incluso ante un borrado directo.
-- 1. Tokens de activación y recuperación.
CREATE TABLE tokens_acceso (
    usuario_id bigint NOT NULL CONSTRAINT tokens_acceso_usuario_fk REFERENCES usuarios ON DELETE CASCADE,
    hash_token char(64) CONSTRAINT tokens_acceso_pk PRIMARY KEY
        CONSTRAINT tokens_acceso_hash_hexadecimal CHECK (hash_token ~ '^[0-9a-f]{64}$'),
    finalidad texto_no_vacio NOT NULL CONSTRAINT tokens_acceso_finalidad_valida
        CHECK (finalidad IN ('activar_cuenta', 'restablecer_contrasena')),
    creado_en timestamptz NOT NULL DEFAULT now(),
    expira_en timestamptz NOT NULL,
    usado_en timestamptz,
    CONSTRAINT tokens_acceso_vencimiento_posterior CHECK (expira_en > creado_en),
    CONSTRAINT tokens_acceso_uso_en_plazo CHECK (usado_en >= creado_en AND usado_en < expira_en)
);
CREATE INDEX tokens_acceso_usuario_sin_usar ON tokens_acceso (usuario_id, expira_en)
    WHERE usado_en IS NULL;
CREATE FUNCTION validar_consumo_token() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.usado_en IS NOT NULL OR NEW.usado_en IS NULL OR clock_timestamp() >= OLD.expira_en THEN
        RAISE EXCEPTION 'El token ya se consumió o venció.' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER tokens_acceso_consumo_unico BEFORE UPDATE OF usado_en ON tokens_acceso
    FOR EACH ROW EXECUTE FUNCTION validar_consumo_token();
REVOKE UPDATE ON tokens_acceso FROM chatbot_aplicacion;
GRANT SELECT, INSERT, DELETE, UPDATE (usado_en) ON tokens_acceso TO chatbot_aplicacion;

-- 2. Los registros anteriores mantienen sus referencias al desactivar un perfil.
ALTER TABLE perfiles_postulante ADD COLUMN activo boolean NOT NULL DEFAULT true;
GRANT INSERT, UPDATE ON perfiles_postulante TO chatbot_aplicacion;

-- 3. Solo se eliminan borradores y las filas que pertenecen a su composición.
CREATE FUNCTION exigir_convocatoria_borrador() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.estado_oferta <> 'borrador' THEN
        RAISE EXCEPTION 'Solo se puede eliminar una convocatoria en borrador.' USING ERRCODE = '23514';
    END IF;
    RETURN OLD;
END;
$$;
CREATE TRIGGER convocatorias_borrado_solo_borrador BEFORE DELETE ON convocatorias
    FOR EACH ROW EXECUTE FUNCTION exigir_convocatoria_borrador();
ALTER TABLE planes_pago DROP CONSTRAINT planes_pago_convocatoria_id_fkey,
    ADD CONSTRAINT planes_pago_convocatoria_id_fkey FOREIGN KEY (convocatoria_id) REFERENCES convocatorias ON DELETE CASCADE;
ALTER TABLE contenidos_academicos DROP CONSTRAINT contenidos_academicos_convocatoria_id_fkey,
    ADD CONSTRAINT contenidos_academicos_convocatoria_id_fkey FOREIGN KEY (convocatoria_id) REFERENCES convocatorias ON DELETE CASCADE;
ALTER TABLE enlaces DROP CONSTRAINT enlaces_convocatoria_id_fkey,
    ADD CONSTRAINT enlaces_convocatoria_id_fkey FOREIGN KEY (convocatoria_id) REFERENCES convocatorias ON DELETE CASCADE;
ALTER TABLE archivos DROP CONSTRAINT archivos_convocatoria_id_fkey,
    ADD CONSTRAINT archivos_convocatoria_id_fkey FOREIGN KEY (convocatoria_id) REFERENCES convocatorias ON DELETE CASCADE;
ALTER TABLE contenidos_docentes DROP CONSTRAINT contenidos_docentes_contenido_id_fkey,
    ADD CONSTRAINT contenidos_docentes_contenido_id_fkey FOREIGN KEY (contenido_id) REFERENCES contenidos_academicos ON DELETE CASCADE;
GRANT DELETE ON convocatorias TO chatbot_aplicacion;
GRANT DELETE ON planes_pago TO chatbot_aplicacion;
GRANT DELETE ON contenidos_academicos TO chatbot_aplicacion;
GRANT DELETE ON docentes TO chatbot_aplicacion;
GRANT DELETE ON medios_pago TO chatbot_aplicacion;
GRANT DELETE ON contactos_institucionales TO chatbot_aplicacion;
-- 4. Las sesiones terminadas se depuran en cada ejecución diaria.
CREATE INDEX sesiones_por_expiracion ON sesiones (expira_en);
CREATE PROCEDURE depurar_accesos() LANGUAGE sql AS $$
    DELETE FROM sesiones WHERE expira_en <= now() OR revocada_en IS NOT NULL;
    DELETE FROM tokens_acceso WHERE least(expira_en, usado_en) < now() - interval '7 days';
$$;
REVOKE EXECUTE ON PROCEDURE depurar_accesos() FROM PUBLIC;
GRANT EXECUTE ON PROCEDURE depurar_accesos() TO chatbot_aplicacion;
