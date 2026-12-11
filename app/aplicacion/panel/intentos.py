"""Límite de intentos fallidos de ingreso, en memoria.

Frena a quien prueba contraseñas una tras otra (fuerza bruta). Se guarda en memoria
porque la aplicación es un solo proceso (las columnas de bloqueo se quitaron en la
migración 23): si el servidor se reinicia, los contadores vuelven a cero, lo que es
aceptable para 3 a 5 usuarios.
"""

import threading
from datetime import timedelta

from app.aplicacion.panel.puertos import Reloj
from app.dominio.errores import DemasiadosIntentos


class LimiteDeIntentos:
    def __init__(self, reloj: Reloj, maximo: int, ventana: timedelta):
        self.reloj = reloj
        self.maximo = maximo
        self.ventana = ventana
        self._fallos: dict[str, list] = {}
        self._candado = threading.Lock()  # uvicorn atiende solicitudes en varios hilos

    def _recientes(self, clave: str) -> list:
        limite = self.reloj.ahora() - self.ventana
        recientes = [momento for momento in self._fallos.get(clave, []) if momento > limite]
        if recientes:
            self._fallos[clave] = recientes
        else:
            self._fallos.pop(clave, None)  # no acumula claves viejas en memoria
        return recientes

    def exigir_disponible(self, clave: str) -> None:
        with self._candado:
            recientes = self._recientes(clave)
            if len(recientes) >= self.maximo:
                espera = recientes[0] + self.ventana - self.reloj.ahora()
                minutos = max(1, -(-int(espera.total_seconds()) // 60))  # redondeo hacia arriba
                raise DemasiadosIntentos(
                    f"Demasiados intentos fallidos. Vuelve a intentarlo en {minutos} minutos."
                )

    def registrar_fallo(self, clave: str) -> None:
        with self._candado:
            self._recientes(clave)
            self._fallos.setdefault(clave, []).append(self.reloj.ahora())

    def olvidar(self, clave: str) -> None:
        with self._candado:
            self._fallos.pop(clave, None)
