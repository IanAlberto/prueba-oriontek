"""Pruebas de pantalla (E2E) del flujo de transferencias.

Cada prueba recibe su propio navegador limpio (fixture `page` de pytest-playwright)
y su propio usuario con cuentas nuevas, así que pueden correr en paralelo.
"""

import json
import re
from decimal import Decimal

import pytest
from playwright.sync_api import Page, Route, expect

from tests.paginas.pagina_login import PaginaLogin
from tests.paginas.pagina_transferencias import PaginaTransferencias
from tests.soporte.dinero import total_esperado

# agregar tag de e2e para ejecucion de pruebas
pytestmark = pytest.mark.e2e

RUTA_API_TRANSFERENCIAS = "**/api/v1/transfers"


def _entrar(page: Page, cliente) -> PaginaTransferencias:
    return PaginaLogin(page).abrir().iniciar_sesion(cliente.usuario, cliente.clave)


# flujo completo
@pytest.mark.humo
def test_transferencia_exitosa_actualiza_saldo_e_historial(page: Page, crear_cliente, bd):
    # se prepara la data para la prueba
    cliente = crear_cliente(("DOP", "5000.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id
    pantalla = _entrar(page, cliente)
    saldo_antes = pantalla.saldo_actual()

    # realiza la transferencia a la cuenta destino y espera la respuesta de la api
    with page.expect_response(RUTA_API_TRANSFERENCIAS) as respuesta_capturada:
        pantalla.transferir(destino, "250.50")
    respuesta = respuesta_capturada.value
    assert respuesta.status == 201, respuesta.text()
    id_transferencia = respuesta.json()["transfer_id"]

    # Valida que el mensaje de exito, el saldo y que se muestre la transferencia en el historial.
    pantalla.verificar_aviso("exito", "Transferencia realizada")
    saldo_esperado = saldo_antes - total_esperado(Decimal("250.50"))
    expect(pantalla.saldo).to_have_text(str(saldo_esperado))
    fila = pantalla.fila_de_transferencia(id_transferencia)
    expect(fila).to_be_visible()
    expect(fila).to_contain_text(destino)
    expect(fila).to_contain_text("250.50 DOP")

    """ Valida que la BD tenga la transferencia registrada y que el saldo de la cuenta origen
        se haya actualizado correctamente."""
    assert bd.saldo(origen) == saldo_esperado
    assert bd.transferencia(id_transferencia) is not None


# ------------------------------------------------------------------ validaciones
@pytest.mark.parametrize(
    ("destino", "monto", "mensaje"),
    [
        pytest.param("otra", "0.50", "El monto mínimo es 1.00", id="monto-menor-al-minimo"),
        pytest.param("otra", "60000.00", "El monto máximo por transacción es 50000.00", id="monto-mayor-al-maximo"),
        pytest.param("otra", "abc", "Monto inválido", id="monto-no-numerico"),
        pytest.param("otra", "1/2", "Monto inválido", id="monto con caracteres no numericos"),
        pytest.param("otra", "", "Monto inválido", id="monto-vacio"),
        pytest.param("misma", "100.00", "No se puede transferir a la misma cuenta", id="misma-cuenta"),
    ],
)
def test_transferencia_invalida_es_rechazada(page: Page, crear_cliente, bd, destino, monto, mensaje):
    """realiza la transferencia y valida que sea rechazada,
    que el saldo no cambie y no se haya registrado en la BD"""
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id
    cuenta_destino = origen if destino == "misma" else crear_cliente(("DOP", "0.00")).cuentas[0].id
    pantalla = _entrar(page, cliente)
    saldo_antes = pantalla.saldo_actual()

    pantalla.transferir(cuenta_destino, monto)

    pantalla.verificar_aviso("error", mensaje)
    expect(pantalla.saldo).to_have_text(str(saldo_antes))
    expect(pantalla.filas_historial).to_have_count(0)
    assert bd.saldo(origen) == saldo_antes
    assert bd.cantidad_transferencias_desde(origen) == 0


# resiliencia (page.route)
def test_error_500_del_servidor_muestra_error_y_no_falso_exito(page: Page, crear_cliente, bd):
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id
    pantalla = _entrar(page, cliente)
    saldo_antes = pantalla.saldo_actual()

    # Se intercepta SOLO el POST de transferencias y se responde un 500 simulado.
    def responder_500(route: Route) -> None:
        if route.request.method == "POST":
            route.fulfill(
                status=500,
                content_type="application/json",
                body=json.dumps({"error": {"code": "ERROR_INTERNO", "message": "Error interno. Intenta más tarde."}}),
            )
        else:
            route.continue_()

    page.route(RUTA_API_TRANSFERENCIAS, responder_500)

    # se realiza la transferencia y se valida que la pantalla muestre el error,
    # que no se haya registrado en la BD y que el saldo no cambie.
    pantalla.transferir(destino, "100.00")

    pantalla.verificar_aviso("error", "Error interno")
    expect(pantalla.aviso).not_to_contain_text("Transferencia realizada")
    # La pantalla no se queda colgada: el botón vuelve a estar disponible.
    expect(pantalla.boton_enviar).to_be_enabled()
    expect(pantalla.boton_enviar).to_have_text("Enviar transferencia")
    expect(pantalla.saldo).to_have_text(str(saldo_antes))
    assert bd.cantidad_transferencias_desde(origen) == 0


def test_respuesta_que_nunca_llega_termina_en_error_sin_colgarse(page: Page, crear_cliente, bd):
    cliente = crear_cliente(("DOP", "1000.00"))
    origen = cliente.cuentas[0].id
    destino = crear_cliente(("DOP", "0.00")).cuentas[0].id
    # Reloj simulado: Para adelantar el tiempo de la página sin esperar de verdad.
    page.clock.install()
    pantalla = _entrar(page, cliente)

    # Se intercepta el POST y NO se responde nunca: simula una latencia infinita.
    peticiones_retenidas: list[Route] = []

    def retener_sin_responder(route: Route) -> None:
        # No se llama a fulfill ni a continue_: la petición queda esperando para siempre.
        if route.request.method == "POST":
            peticiones_retenidas.append(route)
        else:
            route.continue_()

    page.route(RUTA_API_TRANSFERENCIAS, retener_sin_responder)

    pantalla.transferir(destino, "100.00")

    # Mientras espera, el botón queda deshabilitado (evita el doble envío).
    expect(pantalla.boton_enviar).to_be_disabled()
    expect(pantalla.boton_enviar).to_have_text("Procesando…")
    # Se agrega el tiempo al cual se adelanta el reloj (9 s)
    page.clock.run_for(9000)

    pantalla.verificar_aviso("error", "El servidor tardó demasiado en responder")
    expect(pantalla.aviso).not_to_contain_text("Transferencia realizada")
    expect(pantalla.boton_enviar).to_be_enabled()
    assert len(peticiones_retenidas) == 1
    assert bd.cantidad_transferencias_desde(origen) == 0


def test_cuenta_origen_se_puede_cambiar_y_actualiza_saldo(page: Page, crear_cliente):
    cliente = crear_cliente(("DOP", "1000.00"), ("USD", "25.00"))
    cuenta_usd = next(c.id for c in cliente.cuentas if c.moneda == "USD")
    pantalla = _entrar(page, cliente)

    pantalla.cuenta_origen.select_option(cuenta_usd)

    expect(pantalla.saldo).to_have_text("25.00")
    expect(pantalla.moneda_saldo).to_have_text("USD")
    expect(pantalla.moneda).to_have_value("USD")
    expect(page).to_have_url(re.compile(r"/transfers$"))
