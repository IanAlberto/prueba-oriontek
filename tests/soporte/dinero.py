"""
Calcula la comisión y el total a pagar según la regla, para poder comparar con lo que devuelve el sistema.
"""

from decimal import ROUND_HALF_EVEN, Decimal

TASA_COMISION = Decimal("0.0015")  # 0.15 % según el enunciado
CENTAVO = Decimal("0.01")


# calclula la comisión que se cobrará por un monto dado, redondeando a centavos
def comision_esperada(monto: Decimal) -> Decimal:
    return (monto * TASA_COMISION).quantize(CENTAVO, rounding=ROUND_HALF_EVEN)


# calcula el total a pagar por un monto dado, sumando la comisión
def total_esperado(monto: Decimal) -> Decimal:
    return monto + comision_esperada(monto)
