"""
Requisitos importantes

Patrón: Page Object Model (POM)
fixtures aislados por test, configuración externalizada por variables de entorno (`.env.example`)
cero estado compartido entre pruebas para soportar ejecución en paralelo (ej. `pytest -n auto` o `--workers`).

Este archivo define los fixtures de pytest que se usan en todas las pruebas
"""

from collections.abc import Callable, Iterator

import pytest
from playwright.sync_api import APIRequestContext, Playwright

from tests.soporte.base_datos import BaseDatosSoloLectura
from tests.soporte.cliente_api import ClienteBanco, Cuenta
from tests.soporte.configuracion import ConfiguracionPruebas, cargar_configuracion


@pytest.fixture(scope="session")
def configuracion() -> ConfiguracionPruebas:
    """Obtener la configuración de las pruebas desde el archivo .env y devolver un objeto ConfiguracionPruebas."""
    return cargar_configuracion()


@pytest.fixture(scope="session")
def base_url(configuracion: ConfiguracionPruebas) -> str:
    """Devuelve la URL base del SUT para que pytest-playwright la use en page.goto() y page.request()"""
    return configuracion.url_base


@pytest.fixture
def contexto_api(playwright: Playwright, configuracion: ConfiguracionPruebas) -> Iterator[APIRequestContext]:
    """Cliente HTTP nuevo para cada prueba, con tiempo límite. Se cierra al terminar."""
    contexto = playwright.request.new_context(
        base_url=configuracion.url_base,
        timeout=configuracion.tiempo_limite_ms,
    )
    yield contexto
    # Luego de terminar la prueba, se cierra el contexto para evitar fugas de memoria.
    contexto.dispose()


@pytest.fixture
def bd(configuracion: ConfiguracionPruebas) -> BaseDatosSoloLectura:
    """Devuelve el objeto de la base de datos para poder consultar la información guardada por el sistema."""
    return BaseDatosSoloLectura(configuracion.ruta_bd)


@pytest.fixture
def crear_cliente(contexto_api: APIRequestContext) -> Callable[..., ClienteBanco]:
    """Se usa para crear un usuario nuevo para cada prueba, evitando estado compartido entre pruebas."""

    def _crear(*cuentas: tuple[str, str]) -> ClienteBanco:
        respuesta = contexto_api.post(
            "/api/v1/soporte-pruebas/usuarios",
            data={"accounts": [{"currency": moneda, "balance": saldo} for moneda, saldo in cuentas]},
        )
        assert respuesta.status == 201, f"No se pudo crear el usuario de prueba: {respuesta.text()}"
        datos = respuesta.json()
        cliente = ClienteBanco(
            contexto=contexto_api,
            usuario=datos["username"],
            clave=datos["password"],
            cuentas=[Cuenta(c["account_id"], c["currency"]) for c in datos["accounts"]],
        )
        cliente.iniciar_sesion()
        return cliente

    return _crear
