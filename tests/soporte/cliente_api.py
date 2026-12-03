"""Cliente de la API del banco para las pruebas.

En vez de que cada prueba arme la URL, el token y los headers, llama a
cliente.transferir(...) o cliente.consultar_cuenta(...).
Si la API cambia, se corrige aquí y no en cada prueba.
"""

import uuid
from dataclasses import dataclass, field

from playwright.sync_api import APIRequestContext, APIResponse


@dataclass(frozen=True)
class Cuenta:
    id: str
    moneda: str


@dataclass
class ClienteBanco:
    contexto: APIRequestContext
    usuario: str
    clave: str = field(repr=False)  # para que la contraseña no salga en los reportes
    cuentas: list[Cuenta]
    token: str | None = field(default=None, repr=False)

    def iniciar_sesion(self) -> None:
        """Hace login y guarda el token para las siguientes llamadas."""
        respuesta = self.contexto.post(
            "/api/v1/auth/login",
            data={"username": self.usuario, "password": self.clave},
        )
        assert respuesta.status == 200, f"No se pudo iniciar sesión: {respuesta.text()}"
        self.token = respuesta.json()["access_token"]

    def transferir(
        self,
        origen: str,
        destino: str,
        monto: str,
        moneda: str = "DOP",
        clave_idempotencia: str | None = None,
    ) -> APIResponse:
        """Envía una transferencia. Si no se pasa una clave de idempotencia, se crea una nueva."""
        if clave_idempotencia is None:
            clave_idempotencia = str(uuid.uuid4())
        encabezados = self._encabezados_con_token()
        encabezados["Idempotency-Key"] = clave_idempotencia
        return self._enviar_transferencia(origen, destino, monto, moneda, encabezados)

    def transferir_sin_clave_idempotencia(self, origen: str, destino: str, monto: str) -> APIResponse:
        """Solo para probar que la API rechaza una transferencia sin el header Idempotency-Key."""
        return self._enviar_transferencia(origen, destino, monto, "DOP", self._encabezados_con_token())

    def consultar_cuenta(self, id_cuenta: str) -> APIResponse:
        """Consulta la información de la cuenta con el id dado."""
        return self.contexto.get(f"/api/v1/accounts/{id_cuenta}", headers=self._encabezados_con_token())

    def clasificar(self, descripcion: str, monto: str) -> APIResponse:
        """Pide al clasificador de IA la categoría y el riesgo de una transferencia."""
        return self.contexto.post(
            "/api/v1/ai/classify-transfer",
            data={"description": descripcion, "amount": monto},
            headers=self._encabezados_con_token(),
        )

    def _encabezados_con_token(self) -> dict:
        """Esto lo hago para no repetir el authorization header en cada llamada de la API."""
        if self.token is None:
            return {}
        return {"Authorization": f"Bearer {self.token}"}

    def _enviar_transferencia(
        self, origen: str, destino: str, monto: str, moneda: str, encabezados: dict
    ) -> APIResponse:
        """Envía la transferencia a la API."""
        return self.contexto.post(
            "/api/v1/transfers",
            data={"from_account": origen, "to_account": destino, "amount": monto, "currency": moneda},
            headers=encabezados,
        )
