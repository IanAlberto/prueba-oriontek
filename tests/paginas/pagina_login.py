"""Page Object de la pantalla de inicio de sesión (/login)."""

from playwright.sync_api import Page, expect

from tests.paginas.pagina_transferencias import PaginaTransferencias


class PaginaLogin:
    RUTA = "/login"

    def __init__(self, page: Page) -> None:
        self.page = page
        # Localizadores
        self.campo_usuario = page.get_by_label("Usuario")
        self.campo_clave = page.get_by_label("Contraseña")
        self.boton_ingresar = page.get_by_role("button", name="Ingresar")
        self.aviso = page.get_by_test_id("aviso")

    def abrir(self) -> "PaginaLogin":
        # Abrir la página de login y esperar a que el botón de ingresar sea visible
        self.page.goto(self.RUTA)
        expect(self.boton_ingresar).to_be_visible()
        return self

    def iniciar_sesion(self, usuario: str, clave: str) -> PaginaTransferencias:
        # Ingresa las credenciales y hace click en el boton de ingresar y espera a que la pagina de transferencia cargue
        self.campo_usuario.fill(usuario)
        self.campo_clave.fill(clave)
        self.boton_ingresar.click()
        # Wait explicito para esperar que la url cambie
        self.page.wait_for_url("**/transfers")
        return PaginaTransferencias(self.page).esperar_carga()
