"""Pruebas de la API de transferencias."""

import json
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from urllib.parse import urlparse

import pytest

from tests.soporte.dinero import comision_esperada, total_esperado

# agregar tag de api para ejecucion de pruebas
pytestmark = pytest.mark.api


@pytest.mark.humo
@pytest.mark.parametrize(
    "monto",
    [
        pytest.param("100.10", id="monto-normal"),
        pytest.param("1.00", id="monto-minimo"),
        pytest.param("50000.00", id="monto-maximo"),
        # montos donde el redondeo bancario da distinto que el redondeo de siempre
        pytest.param("10.00", id="comision-0.015-redondea-a-0.02"),
        pytest.param("30.00", id="comision-0.045-redondea-a-0.04"),
    ],
)
# flujo positivo
def test_transferencia_exitosa_actualiza_saldos_y_queda_registrada(crear_cliente, bd, monto):
    """realiza la transferencia y valida la respuesta, su comision, los saldos y el registro en la BD"""
    # se prepara la data para la prueba
    cliente = crear_cliente(("DOP", "60000.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id
    saldo_origen_antes = bd.saldo(origen)
    saldo_destino_antes = bd.saldo(destino)
    monto_decimal = Decimal(monto)

    respuesta = cliente.transferir(origen, destino, monto)

    # valida la respuesta de la api
    assert respuesta.status == 201, respuesta.text()
    cuerpo = respuesta.json()
    assert Decimal(cuerpo["amount"]) == monto_decimal
    assert Decimal(cuerpo["fee"]) == comision_esperada(monto_decimal)
    assert Decimal(cuerpo["total_debited"]) == total_esperado(monto_decimal)

    # valida en la BD que al origen se le descontó monto + comisión y al destino le llegó el monto
    assert bd.saldo(origen) == saldo_origen_antes - total_esperado(monto_decimal)
    assert bd.saldo(destino) == saldo_destino_antes + monto_decimal

    # valida en la BD el registro de esta transferencia, buscándola por su id
    registro = bd.transferencia(cuerpo["transfer_id"])
    assert registro is not None, f"La transferencia {cuerpo['transfer_id']} no se guardó"
    assert registro["from_account"] == origen
    assert registro["to_account"] == destino
    assert Decimal(registro["amount_cents"]) / 100 == monto_decimal
    assert Decimal(registro["fee_cents"]) / 100 == comision_esperada(monto_decimal)
    assert registro["created_by"] == cliente.usuario


def test_transferencia_con_saldo_justo_deja_la_cuenta_en_cero(crear_cliente, bd):
    # Se realiza la transferencia con un saldo que alcanza justo para cubrir el monto + comisión.
    # 100.00 + 0.15 de comisión = 100.15, el saldo alcanza justo
    cliente = crear_cliente(("DOP", "100.15"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id

    respuesta = cliente.transferir(origen, destino, "100.00")

    assert respuesta.status == 201, respuesta.text()
    assert bd.saldo(origen) == Decimal("0.00")


# casos negativos
@pytest.mark.parametrize(
    ("monto", "codigo"),
    [
        pytest.param("0.99", "MONTO_MENOR_AL_MINIMO", id="un-centavo-menos-del-minimo"),
        pytest.param("0.00", "MONTO_MENOR_AL_MINIMO", id="monto-cero"),
        pytest.param("50000.01", "MONTO_MAYOR_AL_MAXIMO", id="un-centavo-mas-del-maximo"),
        pytest.param("10.001", "ERROR_VALIDACION", id="tres-decimales"),
        pytest.param("-5.00", "ERROR_VALIDACION", id="monto-negativo"),
        pytest.param("1e3", "ERROR_VALIDACION", id="notacion-cientifica"),
    ],
)
def test_monto_invalido_es_rechazado(crear_cliente, bd, monto, codigo):
    """Valida que la API rechace el monto y que no se mueva dinero ni se guarde nada."""
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id

    respuesta = cliente.transferir(origen, destino, monto)

    assert respuesta.status == 422, respuesta.text()
    assert respuesta.json()["error"]["code"] == codigo
    assert bd.saldo(origen) == Decimal("1000.00")
    assert bd.cantidad_transferencias_desde(origen) == 0


def test_transferencia_a_la_misma_cuenta_es_rechazada(crear_cliente, bd):
    """Valida que la API rechace la transferencia y que no se mueva dinero ni se guarde nada."""
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id

    respuesta = cliente.transferir(origen, origen, "100.00")

    assert respuesta.status == 422, respuesta.text()
    assert respuesta.json()["error"]["code"] == "MISMA_CUENTA"
    assert bd.saldo(origen) == Decimal("1000.00")
    assert bd.cantidad_transferencias_desde(origen) == 0


def test_transferencia_entre_monedas_distintas_es_rechazada(crear_cliente, bd):
    """Valida que la API rechace la transferencia ya que son de monedas distintas
    y que no se mueva dinero ni se guarde nada."""
    # origen en pesos y destino en dólares
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id
    destino_usd = crear_cliente(("USD", "0.00")).cuentas[0].id

    respuesta = cliente.transferir(origen, destino_usd, "100.00")

    assert respuesta.status == 422, respuesta.text()
    assert respuesta.json()["error"]["code"] == "MONEDA_NO_COINCIDE"
    assert bd.saldo(origen) == Decimal("1000.00")
    assert bd.saldo(destino_usd) == Decimal("0.00")


def test_transferencia_a_cuenta_no_existente_es_rechazada(crear_cliente, bd):
    """Valida que la API rechace la transferencia a una cuenta que no existe
    y que no se mueva dinero ni se guarde nada."""
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id

    respuesta = cliente.transferir(origen, "DO-NOEXISTE", "100.00")

    assert respuesta.status == 422, respuesta.text()
    assert respuesta.json()["error"]["code"] == "CUENTA_DESTINO_NO_EXISTE"
    assert bd.saldo(origen) == Decimal("1000.00")
    assert bd.cantidad_transferencias_desde(origen) == 0


def test_transferencia_sin_saldo_suficiente_es_rechazada(crear_cliente, bd):
    """Valida que la API rechace la transferencia a una cuenta sin saldo suficiente
    y que no se mueva dinero ni se guarde nada."""
    # tiene 100.00 pero necesita 100.15 (monto + comisión): le falta un poco
    cliente = crear_cliente(("DOP", "100.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id

    respuesta = cliente.transferir(origen, destino, "100.00")

    assert respuesta.status == 422, respuesta.text()
    assert respuesta.json()["error"]["code"] == "SALDO_INSUFICIENTE"
    assert bd.saldo(origen) == Decimal("100.00")
    assert bd.cantidad_transferencias_desde(origen) == 0


# idempotencia
@pytest.mark.humo
def test_misma_clave_de_idempotencia_debita_una_sola_vez(crear_cliente, bd):
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id
    clave = str(uuid.uuid4())

    # se envía la misma transferencia dos veces con la misma clave
    primera = cliente.transferir(origen, destino, "100.00", clave_idempotencia=clave)
    repetida = cliente.transferir(origen, destino, "100.00", clave_idempotencia=clave)

    # la segunda devuelve la respuesta de la primera, no crea otra
    assert primera.status == 201, primera.text()
    assert repetida.status == 201, repetida.text()
    assert repetida.json() == primera.json()
    assert primera.headers["idempotencia-reproducida"] == "false"
    assert repetida.headers["idempotencia-reproducida"] == "true"

    # valida en la BD que hay un solo registro y que se descontó una sola vez
    assert bd.cantidad_transferencias_con_clave(cliente.usuario, clave) == 1
    assert bd.saldo(origen) == Decimal("1000.00") - total_esperado(Decimal("100.00"))


def test_reusar_la_clave_con_otro_monto_es_rechazado(crear_cliente, bd):
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id
    clave = str(uuid.uuid4())

    primera = cliente.transferir(origen, destino, "100.00", clave_idempotencia=clave)
    con_otro_monto = cliente.transferir(origen, destino, "200.00", clave_idempotencia=clave)

    assert primera.status == 201, primera.text()
    assert con_otro_monto.status == 422, con_otro_monto.text()
    assert con_otro_monto.json()["error"]["code"] == "CLAVE_IDEMPOTENCIA_REUTILIZADA"
    assert bd.cantidad_transferencias_con_clave(cliente.usuario, clave) == 1


def test_transferencia_sin_clave_idempotencia_es_rechazada(crear_cliente, bd):
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id

    respuesta = cliente.transferir_sin_clave_idempotencia(origen, destino, "100.00")

    assert respuesta.status == 400, respuesta.text()
    assert respuesta.json()["error"]["code"] == "CLAVE_IDEMPOTENCIA_REQUERIDA"
    assert bd.cantidad_transferencias_desde(origen) == 0


def test_transferencia_con_clave_que_no_es_uuid_es_rechazada(crear_cliente, bd):
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id

    respuesta = cliente.transferir(origen, destino, "100.00", clave_idempotencia="no-es-un-uuid")

    assert respuesta.status == 400, respuesta.text()
    assert respuesta.json()["error"]["code"] == "CLAVE_IDEMPOTENCIA_INVALIDA"
    assert bd.cantidad_transferencias_desde(origen) == 0


# concurrencia
def _transferir_en_hilo(url_base: str, token: str, cuerpo: dict, clave: str, tiempo_limite_s: float) -> int:
    """Envía una transferencia y devuelve el código HTTP.

    Se usa urllib porque el cliente de Playwright no se puede usar desde varios hilos a la vez.
    """
    # urllib también abre file:// y otros esquemas, por eso solo se permite http o https
    if urlparse(url_base).scheme not in {"http", "https"}:
        raise ValueError(f"URL_BASE_SUT debe ser http o https: {url_base}")
    peticion = urllib.request.Request(  # noqa: S310 - el esquema se valida arriba
        f"{url_base}/api/v1/transfers",
        data=json.dumps(cuerpo).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}", "Idempotency-Key": clave},
    )
    try:
        with urllib.request.urlopen(peticion, timeout=tiempo_limite_s) as respuesta:  # noqa: S310
            return respuesta.status
    except urllib.error.HTTPError as error:
        return error.code


def test_transferencias_simultaneas_nunca_dejan_saldo_negativo(crear_cliente, bd, configuracion):
    # tiene 100.00 y se envían 10 transferencias de 60.00 al mismo tiempo: solo una puede pasar
    cliente = crear_cliente(("DOP", "100.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id
    cuerpo = {"from_account": origen, "to_account": destino, "amount": "60.00", "currency": "DOP"}
    tiempo_limite_s = configuracion.tiempo_limite_ms / 1000

    # cada transferencia lleva su propia clave, así que el sistema las trata como 10 distintas
    with ThreadPoolExecutor(max_workers=10) as hilos:
        envios = [
            hilos.submit(
                _transferir_en_hilo, configuracion.url_base, cliente.token, cuerpo, str(uuid.uuid4()), tiempo_limite_s
            )
            for _ in range(10)
        ]
        estados = [envio.result() for envio in envios]

    assert estados.count(201) == 1, f"Se esperaba solo 1 transferencia aceptada: {estados}"
    assert estados.count(422) == 9, f"Las otras 9 debían rechazarse por saldo insuficiente: {estados}"
    assert bd.saldo(origen) == Decimal("100.00") - total_esperado(Decimal("60.00"))
    assert bd.cantidad_transferencias_desde(origen) == 1


def test_misma_clave_enviada_en_paralelo_debita_una_sola_vez(crear_cliente, bd, configuracion):
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id
    cuerpo = {"from_account": origen, "to_account": destino, "amount": "100.00", "currency": "DOP"}
    clave = str(uuid.uuid4())
    tiempo_limite_s = configuracion.tiempo_limite_ms / 1000

    # las 8 peticiones llevan la misma clave, como si el cliente reintentara muchas veces a la vez
    with ThreadPoolExecutor(max_workers=8) as hilos:
        envios = [
            hilos.submit(_transferir_en_hilo, configuracion.url_base, cliente.token, cuerpo, clave, tiempo_limite_s)
            for _ in range(8)
        ]
        estados = [envio.result() for envio in envios]

    # todas reciben 201, pero en la BD hay una sola transferencia y un solo descuento
    assert estados == [201] * 8, estados
    assert bd.cantidad_transferencias_con_clave(cliente.usuario, clave) == 1
    assert bd.saldo(origen) == Decimal("1000.00") - total_esperado(Decimal("100.00"))
