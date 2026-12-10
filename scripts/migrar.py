"""Aplica las migraciones y cargas pendientes, en el orden de migraciones/secuencia.txt.

Uso, desde la raíz del repositorio:
    python -m scripts.migrar                      aplica lo pendiente
    python -m scripts.migrar --estado             muestra qué está aplicado y qué falta
    python -m scripts.migrar --linea-base ARCHIVO registra hasta ARCHIVO como aplicado,
                                                  sin ejecutarlo (base que ya existía)
    python -m scripts.migrar --crear-usuario-app  crea o actualiza el usuario de la
                                                  aplicación (POSTGRES_APP_* de .env)

Cada archivo se ejecuta junto con su registro en una sola transacción: si falla, no
queda nada a medias ni registrado. Si un archivo ya aplicado cambió, el script se
detiene: los cambios van siempre en una migración nueva.

Se conecta con POSTGRES_USER, el dueño del esquema. La aplicación usa otro usuario,
con permisos mínimos (migración 08).

El registro vive en el esquema «mantenimiento», separado del modelo de negocio y sin
acceso para la aplicación. Las bases creadas antes del 10/12/2026 lo tenían en
«public»: la primera vez se mueve con sus filas (ver preparar_registro).
"""

import argparse
import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg import sql

from app.configuracion import RAIZ, Configuracion, cargar_configuracion

SECUENCIA = RAIZ / "migraciones" / "secuencia.txt"

REGISTRO = "mantenimiento.migraciones_aplicadas"

# Un esquema nuevo no da acceso a nadie más que a su dueño: la aplicación
# (chatbot_aplicacion) no puede leer ni escribir el registro.
CREAR_REGISTRO = """
CREATE TABLE IF NOT EXISTS mantenimiento.migraciones_aplicadas (
    archivo text PRIMARY KEY,
    sha256 char(64) NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    aplicada_en timestamptz NOT NULL DEFAULT now(),
    ejecutada boolean NOT NULL  -- false: registrada como línea base, sin ejecutarse aquí
)
"""


class ErrorMigracion(RuntimeError):
    pass


@dataclass(frozen=True)
class Paso:
    archivo: str  # ruta relativa a la raíz, con «/»
    contenido: str
    sha256: str


def huella(contenido: str) -> str:
    # Se normalizan los saltos de línea: git entrega CRLF en Windows y LF en Linux,
    # y el mismo archivo debe tener la misma huella en ambos.
    return hashlib.sha256(contenido.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def leer_secuencia(raiz: Path = RAIZ, secuencia: Path = SECUENCIA) -> list[Paso]:
    pasos = []
    for linea in secuencia.read_text(encoding="utf-8").splitlines():
        archivo = linea.strip()
        if not archivo or archivo.startswith("#"):
            continue
        ruta = raiz / archivo
        if not ruta.is_file():
            raise ErrorMigracion(f"secuencia.txt nombra un archivo que no existe: {archivo}")
        contenido = ruta.read_text(encoding="utf-8")
        pasos.append(Paso(archivo, contenido, huella(contenido)))
    if len({p.archivo for p in pasos}) != len(pasos):
        raise ErrorMigracion("secuencia.txt repite un archivo.")
    return pasos


def conectar(config: Configuracion, base: str | None = None) -> psycopg.Connection:
    return psycopg.connect(
        host=config.postgres_host,
        port=config.postgres_puerto,
        dbname=base or config.postgres_base,
        user=config.postgres_usuario,
        password=config.postgres_contrasena,
        connect_timeout=5,
    )


def preparar_registro(conexion: psycopg.Connection) -> None:
    """Crea el registro en «mantenimiento». Si la base aún lo tiene en «public» (bases
    anteriores al 10/12/2026), lo mueve con sus filas en vez de crear uno vacío, que
    haría creer que no hay nada aplicado.

    También agrega «mantenimiento» al final de la ruta de búsqueda de esta sesión: la
    migración 08 nombra la tabla sin esquema, y en una base nueva debe encontrarla.
    Lo que las migraciones crean sin esquema sigue yendo a «public», que va primero."""
    conexion.execute("CREATE SCHEMA IF NOT EXISTS mantenimiento")
    if conexion.execute("SELECT to_regclass('public.migraciones_aplicadas')").fetchone()[0]:
        conexion.execute("ALTER TABLE public.migraciones_aplicadas SET SCHEMA mantenimiento")
    conexion.execute(CREAR_REGISTRO)
    conexion.commit()
    conexion.execute("SET search_path TO public, mantenimiento")
    conexion.commit()


def aplicadas(conexion: psycopg.Connection) -> dict[str, str]:
    preparar_registro(conexion)
    return dict(conexion.execute(f"SELECT archivo, sha256 FROM {REGISTRO}").fetchall())


def verificar_huellas(pasos: list[Paso], registradas: dict[str, str]) -> None:
    cambiados = [p.archivo for p in pasos if p.archivo in registradas and registradas[p.archivo] != p.sha256]
    desconocidos = sorted(set(registradas) - {p.archivo for p in pasos})
    if cambiados:
        raise ErrorMigracion(
            "Estos archivos ya se aplicaron y luego cambiaron: " + ", ".join(cambiados)
            + ". Revierte el cambio y escríbelo en una migración nueva."
        )
    if desconocidos:
        raise ErrorMigracion("La base registra archivos que ya no están en secuencia.txt: " + ", ".join(desconocidos))
    # Lo aplicado debe ser un prefijo de la secuencia: no se aplica nada «por detrás».
    vistos_pendientes = False
    for paso in pasos:
        if paso.archivo not in registradas:
            vistos_pendientes = True
        elif vistos_pendientes:
            raise ErrorMigracion(f"{paso.archivo} está aplicado, pero un archivo anterior de la secuencia no.")


def migrar(conexion: psycopg.Connection, pasos: list[Paso], salida=print) -> list[str]:
    registradas = aplicadas(conexion)
    verificar_huellas(pasos, registradas)
    ejecutados = []
    for paso in pasos:
        if paso.archivo in registradas:
            continue
        try:
            with conexion.transaction():
                conexion.execute(paso.contenido)
                conexion.execute(
                    f"INSERT INTO {REGISTRO} (archivo, sha256, ejecutada) VALUES (%s, %s, true)",
                    (paso.archivo, paso.sha256),
                )
        except psycopg.Error as error:
            raise ErrorMigracion(f"Falló {paso.archivo}; no se aplicó nada de ese archivo.\n{error}") from error
        salida(f"Aplicado {paso.archivo}")
        ejecutados.append(paso.archivo)
    if not ejecutados:
        salida("No hay migraciones pendientes.")
    return ejecutados


def linea_base(conexion: psycopg.Connection, pasos: list[Paso], hasta: str, salida=print) -> None:
    nombres = [p.archivo for p in pasos]
    if hasta not in nombres:
        raise ErrorMigracion(f"{hasta} no está en secuencia.txt.")
    registradas = aplicadas(conexion)
    if registradas:
        raise ErrorMigracion("La base ya tiene migraciones registradas: la línea base solo se fija una vez.")
    with conexion.transaction():
        for paso in pasos[: nombres.index(hasta) + 1]:
            conexion.execute(
                f"INSERT INTO {REGISTRO} (archivo, sha256, ejecutada) VALUES (%s, %s, false)",
                (paso.archivo, paso.sha256),
            )
            salida(f"Registrado como línea base: {paso.archivo}")


def crear_usuario_app(conexion: psycopg.Connection, config: Configuracion, salida=print) -> None:
    if not (config.postgres_usuario_app and config.postgres_contrasena_app):
        raise ErrorMigracion("Define POSTGRES_APP_USER y POSTGRES_APP_PASSWORD en .env.")
    existe = conexion.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = %s", (config.postgres_usuario_app,)
    ).fetchone()
    orden = "ALTER ROLE {usuario} WITH LOGIN PASSWORD {clave}" if existe else (
        "CREATE ROLE {usuario} WITH LOGIN PASSWORD {clave} IN ROLE chatbot_aplicacion"
    )
    with conexion.transaction():
        conexion.execute(sql.SQL(orden).format(
            usuario=sql.Identifier(config.postgres_usuario_app),
            clave=sql.Literal(config.postgres_contrasena_app),
        ))
        conexion.execute(sql.SQL("GRANT chatbot_aplicacion TO {}").format(sql.Identifier(config.postgres_usuario_app)))
    salida(f"Usuario de la aplicación listo: {config.postgres_usuario_app} (rol chatbot_aplicacion)")


def estado(conexion: psycopg.Connection, pasos: list[Paso], salida=print) -> None:
    registradas = aplicadas(conexion)
    for paso in pasos:
        if paso.archivo not in registradas:
            marca = "pendiente"
        elif registradas[paso.archivo] != paso.sha256:
            marca = "CAMBIÓ después de aplicarse"
        else:
            marca = "aplicado"
        salida(f"{marca:28} {paso.archivo}")


def main(argumentos: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--estado", action="store_true")
    grupo.add_argument("--linea-base", metavar="ARCHIVO")
    grupo.add_argument("--crear-usuario-app", action="store_true")
    parser.add_argument("--base", help="otra base de datos (por ejemplo, una de pruebas)")
    opciones = parser.parse_args(argumentos)

    sys.stdout.reconfigure(encoding="utf-8")
    config = cargar_configuracion()
    try:
        pasos = leer_secuencia()
        with conectar(config, opciones.base) as conexion:
            if opciones.estado:
                estado(conexion, pasos)
            elif opciones.linea_base:
                linea_base(conexion, pasos, opciones.linea_base)
            elif opciones.crear_usuario_app:
                crear_usuario_app(conexion, config)
            else:
                migrar(conexion, pasos)
    except (ErrorMigracion, psycopg.OperationalError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
