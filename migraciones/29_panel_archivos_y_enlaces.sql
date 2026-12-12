-- 29. Panel, etapa 6: archivos y enlaces.
-- El panel sube, reemplaza y retira archivos, y registra y retira enlaces. Las reglas
-- viven en el dominio (app/dominio/archivos.py), que da el mensaje claro; aquí se
-- repite lo esencial como última barrera, por si alguien escribe sin pasar por él.
-- La aplicación ya tiene INSERT y UPDATE en archivos y enlaces, y ningún DELETE en
-- archivos: un archivo nunca se borra, se retira (vigente = false) y el físico se
-- conserva (sección 5 del plan).

-- Una convocatoria tiene un solo brochure y un solo afiche vigentes: subir otro
-- reemplaza al anterior. Los documentos informativos pueden ser varios. (La guía de
-- titulación ya tiene su índice único desde la 15.)
CREATE UNIQUE INDEX archivos_vigente_unico_por_convocatoria
    ON archivos (convocatoria_id, tipo)
    WHERE vigente AND tipo IN ('brochure', 'afiche');

-- El formato según el tipo: la guía y las plantillas son documentos para leer o
-- llenar (PDF); el QR es una imagen que se escanea.
ALTER TABLE archivos ADD CONSTRAINT archivos_formato_por_tipo CHECK (
    (tipo NOT IN ('guia_titulacion', 'plantilla') OR tipo_mime = 'application/pdf')
    AND (tipo <> 'qr_pago' OR tipo_mime IN ('image/png', 'image/jpeg'))
);

-- El grupo de estudiantes es una invitación de WhatsApp: https://chat.whatsapp.com/<código>.
-- El panel la guarda sin parámetros (?mode=…). Es opcional: cada coordinación decide si
-- la carga (decisión del 12/12/2026); no es requisito para abrir inscripciones.
ALTER TABLE enlaces ADD CONSTRAINT enlaces_grupo_es_invitacion_whatsapp CHECK (
    tipo <> 'grupo_estudiantes' OR url ~ '^https://chat\.whatsapp\.com/[A-Za-z0-9]{10,64}$'
);
