"""
Consulta a la BD para verificar la informacion guardada por el sistema. Solo lectura para no modificar nada.
"""

import sqlite3
from decimal import Decimal
from pathlib import Path


class BaseDatosSoloLectura:
    def __init__(self, ruta: Path) -> None:
        # Se define la ruta a la base de datos
        if not ruta.exists():
            raise FileNotFoundError(f"No existe la base de datos del sistema: {ruta}. ¿Está corriendo el sistema?")
        self._uri = f"{ruta.as_uri()}?mode=ro"

    def _consultar(self, sql: str, parametros: tuple) -> list[sqlite3.Row]:
        # se abre la conexion a la base de datos en modo solo lectura y se ejecuta la consulta
        conexion = sqlite3.connect(self._uri, uri=True)
        conexion.row_factory = sqlite3.Row
        try:
            return conexion.execute(sql, parametros).fetchall()
        finally:
            # Para evitar el error de memoria cerramos la conexion a la BD
            conexion.close()

    def saldo(self, id_cuenta: str) -> Decimal:
        # Se obtiene el saldo de la cuenta, se convierte a pesos y se retorna en decimales
        filas = self._consultar("SELECT balance_cents FROM accounts WHERE account_id = ?", (id_cuenta,))
        assert filas, f"La cuenta {id_cuenta} no existe en la base de datos"
        return Decimal(filas[0]["balance_cents"]) / 100

    def transferencia(self, id_transferencia: str) -> dict | None:
        # Se obtiene la informacion de la transferencia con el id dado.
        filas = self._consultar("SELECT * FROM transfers WHERE transfer_id = ?", (id_transferencia,))
        return dict(filas[0]) if filas else None

    def cantidad_transferencias_desde(self, id_cuenta: str) -> int:
        # Se obtiene la cantidad de transferencias realizadas desde la cuenta con el id dado.
        filas = self._consultar("SELECT COUNT(*) AS n FROM transfers WHERE from_account = ?", (id_cuenta,))
        return filas[0]["n"]

    def cantidad_transferencias_con_clave(self, usuario: str, clave: str) -> int:
        # Se obtiene la cantidad de transferencias realizadas con un usuario y clave específicos.
        filas = self._consultar(
            "SELECT COUNT(*) AS n FROM transfers WHERE created_by = ? AND idempotency_key = ?", (usuario, clave)
        )
        return filas[0]["n"]
