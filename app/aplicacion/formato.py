"""Formato de importes, fechas y listas en los textos que lee el interesado."""

from datetime import date
from decimal import Decimal


def unir_opciones(opciones: list[str], conjuncion: str = "y") -> str:
    if len(opciones) == 1:
        return opciones[0]
    return f"{', '.join(opciones[:-1])} {conjuncion} {opciones[-1]}"


def formatear_importe(importe: Decimal, moneda: str | None) -> str:
    """1000.00 BOB → «Bs 1.000,00» (separadores bolivianos)."""
    texto = f"{importe:,.2f}".translate(str.maketrans(",.", ".,"))
    simbolo = "Bs" if moneda == "BOB" else moneda
    return f"{simbolo} {texto}"


def formatear_porcentaje(porcentaje: Decimal) -> str:
    """10.00 → «10 %»; 12.50 → «12,5 %»."""
    texto = f"{porcentaje.normalize():f}".replace(".", ",")
    return f"{texto} %"


def formatear_telefono(telefono: str) -> str:
    """+59170000000 → «+591 70000000»."""
    return f"+591 {telefono[4:]}" if telefono.startswith("+591") else telefono


def formatear_fecha(fecha: date) -> str:
    return f"{fecha:%d/%m/%Y}"
