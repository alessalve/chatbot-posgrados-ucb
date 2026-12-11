"""Reglas de pagos que se gestionan desde el panel: el plan de pago de cada convocatoria,
las cuentas bancarias institucionales y los descuentos.

Python puro: se prueba sin base de datos (tests/test_pagos_dominio.py). La base repite
las reglas esenciales como última barrera (CHECK planes_pago_total_cuadra, cuotas
completas, montos y porcentajes en rango, nombre de descuento único).
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.dominio.convocatorias import LONGITUD_MAXIMA_TEXTO_CORTO, LONGITUD_MAXIMA_TEXTO_LARGO, _texto
from app.dominio.errores import ReglaIncumplida

# Monedas que el chat sabe nombrar: «Bs» para bolivianos; las demás, con su código.
MONEDAS = {"BOB": "Bolivianos (Bs)", "USD": "Dólares (USD)"}
TIPOS_CUENTA = ("Corriente", "Caja de ahorro")

# numeric(12,2) en la base.
MONTO_MAXIMO = Decimal("9999999999.99")
CUOTAS_MAXIMAS = 60
CENTAVO = Decimal("0.01")


def importe(valor: str | None, campo: str) -> Decimal | None:
    """Lee un importe tal como se escribe: «4300», «4300.50», «4.300,50» o «4300,5».
    Vacío: sin dato. Con más de dos decimales, o negativo, se explica el error."""
    if valor is None or not valor.strip():
        return None
    limpio = valor.strip().replace(" ", "")
    if "," in limpio:  # formato boliviano: punto de miles, coma decimal
        limpio = limpio.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", limpio):  # «4.300»: punto de miles, sin decimales
        limpio = limpio.replace(".", "")
    try:
        numero = Decimal(limpio)
    except InvalidOperation:
        raise ReglaIncumplida(f"«{campo}» debe ser un importe, por ejemplo 4300 o 4300,50.") from None
    if not numero.is_finite() or numero < 0 or numero > MONTO_MAXIMO:
        raise ReglaIncumplida(f"«{campo}» debe ser un importe positivo.")
    if numero != numero.quantize(CENTAVO):
        raise ReglaIncumplida(f"«{campo}» admite hasta dos decimales.")
    return numero.quantize(CENTAVO)


def mostrar_importe(numero: Decimal, moneda: str) -> str:
    """4300.00 → «Bs 4.300,00», como lo escribe el chat."""
    texto = f"{numero:,.2f}".translate(str.maketrans(",.", ".,"))
    return f"{'Bs' if moneda == 'BOB' else moneda} {texto}"


@dataclass(frozen=True)
class PlanDePago:
    """El plan de una convocatoria: solo el total, o un pago inicial más cuotas iguales.

    El chat publica los montos tal como están aquí: no calcula nada (decisión del
    09/12/2026). Por eso el total tiene que cuadrar con lo que suman las partes."""

    monto_total: Decimal | None
    nombre: str | None = "Regular"
    moneda: str = "BOB"
    pago_inicial: Decimal | None = None
    cantidad_cuotas: int | None = None
    monto_cuota: Decimal | None = None
    requiere_pago_inicial: bool = False
    condiciones: str | None = None

    @property
    def en_cuotas(self) -> bool:
        return self.cantidad_cuotas is not None

    def validado(self) -> "PlanDePago":
        nombre = _texto(self.nombre, "Nombre del plan", LONGITUD_MAXIMA_TEXTO_CORTO) or "Regular"
        if self.moneda not in MONEDAS:
            raise ReglaIncumplida("Elige una moneda de la lista.")
        if not self.monto_total:
            raise ReglaIncumplida("Escribe el monto total del programa.")
        condiciones = _texto(self.condiciones, "Condiciones", LONGITUD_MAXIMA_TEXTO_LARGO)
        partes = (self.pago_inicial, self.cantidad_cuotas, self.monto_cuota)

        if all(p is None for p in partes):
            if self.requiere_pago_inicial:
                raise ReglaIncumplida("Solo un plan en cuotas tiene pago inicial que exigir para inscribirse.")
            return PlanDePago(self.monto_total, nombre, self.moneda, condiciones=condiciones)

        if any(p is None for p in partes):
            raise ReglaIncumplida("Para un plan en cuotas escribe el pago inicial (puede ser 0), "
                                  "la cantidad de cuotas y el monto de cada cuota.")
        if not 1 <= self.cantidad_cuotas <= CUOTAS_MAXIMAS:
            raise ReglaIncumplida(f"La cantidad de cuotas debe estar entre 1 y {CUOTAS_MAXIMAS}.")
        if not self.monto_cuota:
            raise ReglaIncumplida("El monto de cada cuota debe ser mayor que cero.")
        if self.requiere_pago_inicial and not self.pago_inicial:
            raise ReglaIncumplida("Para exigir el pago inicial al inscribirse, el pago inicial debe ser mayor que cero.")
        suma = self.pago_inicial + self.cantidad_cuotas * self.monto_cuota
        if suma != self.monto_total:
            m = self.moneda
            raise ReglaIncumplida(
                f"El total no cuadra: el pago inicial ({mostrar_importe(self.pago_inicial, m)}) más "
                f"{self.cantidad_cuotas} cuotas de {mostrar_importe(self.monto_cuota, m)} suman "
                f"{mostrar_importe(suma, m)}, pero el total escrito es {mostrar_importe(self.monto_total, m)}.")
        return PlanDePago(self.monto_total, nombre, self.moneda, self.pago_inicial, self.cantidad_cuotas,
                          self.monto_cuota, self.requiere_pago_inicial, condiciones)


def _solo_digitos(valor: str | None, campo: str, obligatorio: bool) -> str | None:
    """Número de cuenta o NIT: dígitos, con guiones o espacios opcionales que se quitan."""
    texto = _texto(valor, campo, 40)
    if texto is None:
        if obligatorio:
            raise ReglaIncumplida(f"Escribe el {campo.lower()}.")
        return None
    limpio = re.sub(r"[\s-]", "", texto)
    if not limpio.isdigit():
        raise ReglaIncumplida(f"El {campo.lower()} solo lleva números (y guiones, si los tiene).")
    return limpio


@dataclass(frozen=True)
class CuentaBancaria:
    """Una cuenta institucional para depósito o transferencia (vale para todos los programas)."""

    banco: str | None
    tipo_cuenta: str | None
    numero_cuenta: str | None
    titular: str | None
    nit: str | None = None

    def validada(self) -> "CuentaBancaria":
        banco = _texto(self.banco, "Banco", LONGITUD_MAXIMA_TEXTO_CORTO)
        titular = _texto(self.titular, "Titular", LONGITUD_MAXIMA_TEXTO_CORTO)
        if banco is None:
            raise ReglaIncumplida("Escribe el nombre del banco.")
        if self.tipo_cuenta not in TIPOS_CUENTA:
            raise ReglaIncumplida("Elige el tipo de cuenta de la lista.")
        if titular is None:
            raise ReglaIncumplida("Escribe a nombre de quién está la cuenta.")
        return CuentaBancaria(banco, self.tipo_cuenta, _solo_digitos(self.numero_cuenta, "Número de cuenta", True),
                              titular, _solo_digitos(self.nit, "NIT", False))


def porcentaje(valor: str | None) -> Decimal | None:
    """«10», «12,5» o «12.5». Mayor que 0 y hasta 100, con dos decimales como máximo."""
    if valor is None or not valor.strip():
        return None
    try:
        numero = Decimal(valor.strip().replace(",", ".").rstrip("%").strip())
    except InvalidOperation:
        raise ReglaIncumplida("El porcentaje debe ser un número, por ejemplo 10 o 12,5.") from None
    if not numero.is_finite() or not 0 < numero <= 100:
        raise ReglaIncumplida("El porcentaje debe ser mayor que 0 y como máximo 100.")
    if numero != numero.quantize(CENTAVO):
        raise ReglaIncumplida("El porcentaje admite hasta dos decimales.")
    return numero


@dataclass(frozen=True)
class Descuento:
    """Vale para todos los programas. Sin perfil, para todas las personas (por ejemplo,
    el del pago al contado); con perfil, solo para quien tenga ese perfil."""

    nombre: str | None
    porcentaje: Decimal | None
    perfil_id: int | None = None
    descripcion: str | None = None

    def validado(self) -> "Descuento":
        nombre = _texto(self.nombre, "Nombre", LONGITUD_MAXIMA_TEXTO_CORTO)
        if nombre is None:
            raise ReglaIncumplida("Escribe el nombre del descuento.")
        if self.porcentaje is None or not 0 < self.porcentaje <= 100:
            raise ReglaIncumplida("El porcentaje debe ser mayor que 0 y como máximo 100.")
        return Descuento(nombre, self.porcentaje, self.perfil_id,
                         _texto(self.descripcion, "Descripción", LONGITUD_MAXIMA_TEXTO_LARGO))
