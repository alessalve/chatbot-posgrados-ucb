-- 28. Panel, etapa 5: el panel registra y corrige los contactos institucionales.
-- La 24 los dejó en solo lectura para la aplicación y la 27 le permitió borrarlos;
-- faltaban crear y editar. Las reglas de la tabla (al menos un correo o un teléfono,
-- forma de cada uno) siguen como última barrera.
GRANT INSERT, UPDATE ON contactos_institucionales TO chatbot_aplicacion;
