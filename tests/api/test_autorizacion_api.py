"""Pruebas de control de acceso: sin token, token inválido y cuentas de otro usuario."""

from decimal import Decimal

import pytest

# etiqueta api para poder correr solo estas pruebas (pytest -m api)
pytestmark = pytest.mark.api


def _danar_token(token: str) -> str:
    # este metodo toma el token e invierte los caracteres
    cabecera, datos, firma = token.split(".")
    return f"{cabecera}.{datos}.{firma[::-1]}"


# sin autenticación
@pytest.mark.parametrize(
    ("token", "codigo"),
    [
        pytest.param(None, "NO_AUTENTICADO", id="sin-token"),
        pytest.param("token.inventado.123", "TOKEN_INVALIDO", id="token-falso"),
    ],
)
def test_transferencia_sin_token_valido_es_rechazada(crear_cliente, bd, token, codigo):
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id
    # se reemplaza el token real del cliente por el del caso
    cliente.token = token

    respuesta = cliente.transferir(origen, destino, "100.00")

    assert respuesta.status == 401, respuesta.text()
    assert respuesta.json()["error"]["code"] == codigo
    assert bd.cantidad_transferencias_desde(origen) == 0


def test_transferencia_con_token_alterado_es_rechazada(crear_cliente, bd):
    # un token real al que alguien le cambió la firma
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id
    cliente.token = _danar_token(cliente.token)

    respuesta = cliente.transferir(origen, destino, "100.00")

    assert respuesta.status == 401, respuesta.text()
    assert respuesta.json()["error"]["code"] == "TOKEN_INVALIDO"
    assert bd.cantidad_transferencias_desde(origen) == 0


# cuentas de otro usuario
@pytest.mark.humo
def test_no_se_puede_transferir_desde_una_cuenta_ajena(crear_cliente, bd):
    atacante = crear_cliente(("DOP", "10.00"))
    victima = crear_cliente(("DOP", "1000.00"))
    cuenta_victima = victima.cuentas[0].id
    cuenta_atacante = atacante.cuentas[0].id

    # el atacante usa su propio token, pero pone como origen la cuenta de la víctima
    respuesta = atacante.transferir(cuenta_victima, cuenta_atacante, "500.00")

    assert respuesta.status == 403, respuesta.text()
    assert respuesta.json()["error"]["code"] == "CUENTA_NO_AUTORIZADA"
    # valida en la BD que a la víctima no se le descontó nada
    assert bd.saldo(cuenta_victima) == Decimal("1000.00")
    assert bd.cantidad_transferencias_desde(cuenta_victima) == 0


def test_no_se_puede_consultar_una_cuenta_ajena(crear_cliente):
    curioso = crear_cliente(("DOP", "10.00"))
    otra_persona = crear_cliente(("DOP", "1000.00"))

    respuesta = curioso.consultar_cuenta(otra_persona.cuentas[0].id)

    assert respuesta.status == 403, respuesta.text()
    assert respuesta.json()["error"]["code"] == "CUENTA_NO_AUTORIZADA"
    # la respuesta no debe mostrar el saldo de la otra persona
    assert "balance" not in respuesta.json()


def test_cuenta_que_no_existe_responde_igual_que_cuenta_ajena(crear_cliente):
    """Si las respuestas fueran distintas, alguien podría probar números y saber qué cuentas existen."""
    cliente = crear_cliente(("DOP", "10.00"))
    otra_persona = crear_cliente(("DOP", "10.00"))

    ajena = cliente.consultar_cuenta(otra_persona.cuentas[0].id)
    inexistente = cliente.consultar_cuenta("DO-NOEXISTE")

    assert ajena.status == 403
    assert inexistente.status == 403
    assert ajena.json() == inexistente.json()
