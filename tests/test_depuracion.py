"""La depuración diaria de conversaciones (migración 26) corre en segundo plano."""

import threading
from types import SimpleNamespace

from app.main import depurar_periodicamente


class RegistroFalso:
    def __init__(self, fallar: bool = False):
        self.llamadas = 0
        self.fallar = fallar
        self.accesos = 0

    def depurar_accesos(self):
        self.accesos += 1

    def depurar(self) -> None:
        self.llamadas += 1
        if self.fallar:
            raise RuntimeError("base caída")


def correr(registro: RegistroFalso) -> threading.Thread:
    detener = threading.Event()
    detener.set()  # que termine después de la primera vuelta
    hilo = threading.Thread(target=depurar_periodicamente,
                            args=(SimpleNamespace(registro=registro), detener))
    hilo.start()
    hilo.join(timeout=5)
    return hilo


def test_depura_al_arrancar_y_se_detiene_al_apagar():
    registro = RegistroFalso()
    assert not correr(registro).is_alive()
    assert registro.llamadas == registro.accesos == 1


def test_un_fallo_no_detiene_la_aplicacion():
    registro = RegistroFalso(fallar=True)
    assert not correr(registro).is_alive()
    assert registro.llamadas == registro.accesos == 1
