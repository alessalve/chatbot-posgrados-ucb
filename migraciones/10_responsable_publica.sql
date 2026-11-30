-- 10: el responsable académico también publica versiones de los programas de su
-- alcance (decisión del 30/11/2026). Antes solo podía registrar, editar y duplicar.

INSERT INTO permisos_roles (rol, operacion)
VALUES ('responsable_academico', 'publicar_convocatoria');

UPDATE roles
SET descripcion = 'Registra, edita, duplica y publica los programas de su alcance y atiende '
               || 'sus consultas académicas.'
WHERE codigo = 'responsable_academico';
