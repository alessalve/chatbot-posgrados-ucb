-- 12: se quita la auditoría de cambios (decisión del 30/11/2026).
--
-- La edición desde el panel no registrará quién cambió un dato, cuándo ni por qué.
-- El problema que motivó la funcionalidad (aclaraciones repetidas cuando cambian
-- fechas o condiciones) se atiende con que el chatbot responda siempre con la
-- información vigente de la base.
--
-- Se conservan: usuarios, roles, permisos por alcance, sesiones, el rol de
-- aplicación sin privilegios de superusuario y convocatorias.version, que sigue
-- evitando que dos personas se pisen al editar la misma versión.
-- La tabla no tenía filas: el panel que la escribiría todavía no existía.

DROP TABLE auditoria;
