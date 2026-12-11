"""Adaptadores de salida del panel que no necesitan base: Argon2, SMTP y el filtro del registro."""

import logging
import smtplib

import pytest

from app.adaptadores.salida.correo import smtp as modulo_smtp
from app.adaptadores.salida.correo.smtp import CorreoSmtp
from app.adaptadores.salida.seguridad.argon2 import HashArgon2
from app.aplicacion.errores import CorreoNoDisponible
from app.main import OcultarEnlacesDeAcceso

# --- Argon2 --------------------------------------------------------------------------------------


def test_argon2id_verifica_la_contrasena_correcta_y_rechaza_otra():
    hashes = HashArgon2()
    guardado = hashes.calcular("caballo correcto batería grapa")
    assert guardado.startswith("$argon2id$")
    assert hashes.verificar(guardado, "caballo correcto batería grapa")
    assert not hashes.verificar(guardado, "caballo correcto bateria grapa")
    assert not hashes.necesita_actualizarse(guardado)


def test_la_misma_contrasena_da_hashes_distintos():
    # Cada hash lleva su propia sal aleatoria: dos personas con la misma contraseña no se delatan.
    hashes = HashArgon2()
    assert hashes.calcular("misma frase de prueba") != hashes.calcular("misma frase de prueba")


def test_un_hash_dañado_no_rompe_el_ingreso():
    assert not HashArgon2().verificar("no-es-un-hash", "cualquier cosa")


# --- SMTP --------------------------------------------------------------------------------------------


class ServidorFalso:
    """Imita smtplib.SMTP y anota lo que el adaptador le pide."""

    pasos: list = []
    falla_en: str | None = None

    def __init__(self, servidor, puerto, timeout):
        ServidorFalso.pasos = [("conectar", servidor, puerto, timeout)]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        ServidorFalso.pasos.append(("cerrar",))

    def _paso(self, nombre, *datos):
        if ServidorFalso.falla_en == nombre:
            raise smtplib.SMTPAuthenticationError(535, b"rechazado")
        ServidorFalso.pasos.append((nombre, *datos))

    def starttls(self, context):
        self._paso("starttls", context.verify_mode)

    def login(self, usuario, contrasena):
        self._paso("login", usuario)

    def send_message(self, mensaje):
        self._paso("enviar", mensaje["From"], mensaje["To"], mensaje["Subject"], mensaje.get_content())


@pytest.fixture
def servidor(monkeypatch):
    ServidorFalso.falla_en = None
    monkeypatch.setattr(modulo_smtp.smtplib, "SMTP", ServidorFalso)
    return ServidorFalso


def test_smtp_cifra_antes_de_autenticarse_y_envia(servidor):
    import ssl

    CorreoSmtp("smtp.ejemplo.test", 587, "panel", "secreto", "Posgrados <panel@ucb.edu.bo>").enviar(
        "ana@ucb.edu.bo", "Activa tu acceso", "Hola, Ana.")
    nombres = [paso[0] for paso in servidor.pasos]
    assert nombres == ["conectar", "starttls", "login", "enviar", "cerrar"]
    assert servidor.pasos[1] == ("starttls", ssl.CERT_REQUIRED)  # se verifica el certificado
    assert servidor.pasos[3][:4] == ("enviar", "Posgrados <panel@ucb.edu.bo>", "ana@ucb.edu.bo", "Activa tu acceso")
    assert all("secreto" not in str(paso) for paso in servidor.pasos)


def test_smtp_sin_usuario_no_se_autentica(servidor):
    CorreoSmtp("smtp.ejemplo.test", 25, "", "", "panel@ucb.edu.bo").enviar("ana@ucb.edu.bo", "A", "B")
    assert "login" not in [paso[0] for paso in servidor.pasos]


@pytest.mark.parametrize("falla", ["starttls", "login", "enviar"])
def test_un_fallo_del_servidor_se_traduce_a_correo_no_disponible(servidor, falla):
    servidor.falla_en = falla
    with pytest.raises(CorreoNoDisponible):
        CorreoSmtp("smtp.ejemplo.test", 587, "panel", "secreto", "panel@ucb.edu.bo").enviar("a@ucb.edu.bo", "A", "B")


def test_un_servidor_inalcanzable_tambien(monkeypatch):
    def rechazar(*_, **__):
        raise ConnectionRefusedError("sin servidor")

    monkeypatch.setattr(modulo_smtp.smtplib, "SMTP", rechazar)
    with pytest.raises(CorreoNoDisponible):
        CorreoSmtp("smtp.ejemplo.test", 587, "", "", "panel@ucb.edu.bo").enviar("a@ucb.edu.bo", "A", "B")


# --- Registro de accesos ------------------------------------------------------------------------------


def registro_de_acceso(ruta: str) -> logging.LogRecord:
    # Misma forma que el registro de accesos de uvicorn: cliente, método, ruta, versión, código.
    return logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1,
                             '%s - "%s %s HTTP/%s" %d', ("10.0.0.1:5000", "GET", ruta, "1.1", 200), None)


@pytest.mark.parametrize("ruta", ["/panel/acceso/AbC-123_xyz", "/panel/acceso/AbC-123_xyz?x=1"])
def test_el_token_del_enlace_no_queda_en_el_registro(ruta):
    registro = registro_de_acceso(ruta)
    assert OcultarEnlacesDeAcceso().filter(registro)
    assert "AbC-123_xyz" not in registro.getMessage()
    assert "/panel/acceso/…" in registro.getMessage()


def test_las_demas_rutas_quedan_igual():
    registro = registro_de_acceso("/panel/usuarios/5")
    OcultarEnlacesDeAcceso().filter(registro)
    assert "/panel/usuarios/5" in registro.getMessage()


def test_el_filtro_esta_instalado_en_uvicorn():
    assert any(isinstance(f, OcultarEnlacesDeAcceso) for f in logging.getLogger("uvicorn.access").filters)
