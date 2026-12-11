"""Crea el primer administrador del panel y le envía el enlace de activación.

    python -m scripts.crear_administrador --nombre "Nombre Apellido" --correo nombre@ucb.edu.bo

Solo funciona mientras no haya un administrador activo: las demás cuentas se crean
desde el panel. Sin SMTP configurado (desarrollo), el correo con el enlace se
escribe en esta consola. La contraseña la define la persona al abrir el enlace:
nadie más la conoce.
"""

import argparse
import logging
import sys

from app.composicion import conexiones_de_la_aplicacion, construir_panel
from app.configuracion import cargar_configuracion
from app.dominio.errores import ReglaIncumplida


def main(argumentos: list[str] | None = None) -> int:
    lector = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    lector.add_argument("--nombre", required=True)
    lector.add_argument("--correo", required=True)
    opciones = lector.parse_args(argumentos)

    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")  # el correo de desarrollo sale por el registro
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    config = cargar_configuracion()
    panel = construir_panel(config, conexiones_de_la_aplicacion(config))
    try:
        resultado = panel.usuarios.crear_primer_administrador(opciones.nombre, opciones.correo)
    except ReglaIncumplida as error:
        print(f"No se creó el administrador: {error.mensaje}")
        return 1
    print(f"Administrador creado (id {resultado.usuario_id}). {' '.join(resultado.avisos)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
