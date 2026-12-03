"""Reglas de dinero. Aritmética decimal exacta: nunca float.

- En la API los montos viajan como texto ("250.50") para no perder precisión en JSON.
- En SQLite se guardan como enteros de centavos: SQLite no tiene un tipo decimal
  exacto (una columna DECIMAL se guarda como REAL, que es float binario).
"""

import re
from decimal import ROUND_HALF_EVEN, Decimal

CENTAVO = Decimal("0.01")
TASA_COMISION = Decimal("0.0015")  # 0.15 %
MONTO_MINIMO = Decimal("1.00")
MONTO_MAXIMO = Decimal("50000.00")

# Hasta 9 dígitos enteros y como máximo 2 decimales. Rechaza "1e3", "-5", "10.001", " 10".
PATRON_MONTO = r"^\d{1,9}(\.\d{1,2})?$"
_REGEX_MONTO = re.compile(PATRON_MONTO)


def convertir_monto(texto: str) -> Decimal:
    if not _REGEX_MONTO.fullmatch(texto):
        raise ValueError("formato de monto inválido")
    return Decimal(texto).quantize(CENTAVO)


def calcular_comision(monto: Decimal) -> Decimal:
    """Comisión del 0.15 % con redondeo bancario (mitad al par) a 2 decimales.

    Ejemplos: 10.00 -> 0.015 -> 0.02 ; 30.00 -> 0.045 -> 0.04 ; 100.10 -> 0.15015 -> 0.15
    """
    return (monto * TASA_COMISION).quantize(CENTAVO, rounding=ROUND_HALF_EVEN)


def a_centavos(monto: Decimal) -> int:
    return int((monto.quantize(CENTAVO) * 100).to_integral_exact())


def desde_centavos(centavos: int) -> Decimal:
    return (Decimal(centavos) / 100).quantize(CENTAVO)


def formatear(monto: Decimal) -> str:
    return str(monto.quantize(CENTAVO))
