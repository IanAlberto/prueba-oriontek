"""Page Object de la pantalla de transferencias (/transfers)."""

from decimal import Decimal

from playwright.sync_api import Locator, Page, expect


class PaginaTransferencias:
    def __init__(self, page: Page) -> None:
        # localizadores
        self.page = page
        self.cuenta_origen = page.get_by_label("Cuenta origen")
        self.cuenta_destino = page.get_by_label("Cuenta destino")
        self.monto = page.get_by_label("Monto")
        self.moneda = page.get_by_label("Moneda")
        self.boton_enviar = page.get_by_test_id("boton-enviar")
        self.saldo = page.get_by_test_id("saldo")
        self.moneda_saldo = page.get_by_test_id("moneda-saldo")
        self.aviso = page.get_by_test_id("aviso")
        self.filas_historial = page.get_by_test_id("fila-historial")

    def esperar_carga(self) -> "PaginaTransferencias":
        # Se valida que el saldo no sea - para asegurarse de que la página cargó y no está en estado de carga.
        expect(self.saldo).not_to_have_text("—")
        return self

    def saldo_actual(self) -> Decimal:
        # Devuelve el saldo actual de la cuenta en decimales. Para evitar un error encontrado en la prueba del junior
        return Decimal(self.saldo.inner_text())

    def transferir(self, destino: str, monto: str) -> None:
        # Llena los campos de la transferencia y hace click en enviar.
        self.cuenta_destino.fill(destino)
        self.monto.fill(monto)
        self.boton_enviar.click()

    def fila_de_transferencia(self, id_transferencia: str) -> Locator:
        # Devuelve el locator de la fila del historial de transferencias con el id dado.
        return self.page.locator(f'[data-testid="fila-historial"][data-id-transferencia="{id_transferencia}"]')

    def verificar_aviso(self, tipo: str, texto: str) -> None:
        """tipo: "exito" o "error". Se verifican las dos cosas: el texto y el tipo de aviso."""
        expect(self.aviso).to_be_visible()
        expect(self.aviso).to_have_attribute("data-tipo", tipo)
        expect(self.aviso).to_contain_text(texto)
