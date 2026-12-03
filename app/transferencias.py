"""Lógica de las transferencias: validaciones, idempotencia y descuento del saldo."""

import hashlib
import json
import sqlite3
import uuid
from dataclasses import dataclass
from decimal import Decimal

from app.dinero import (
    MONTO_MAXIMO,
    MONTO_MINIMO,
    a_centavos,
    calcular_comision,
    desde_centavos,
    formatear,
)
from app.errores import ErrorApi


@dataclass(frozen=True)
class SolicitudTransferencia:
    cuenta_origen: str
    cuenta_destino: str
    monto: Decimal
    moneda: str

    def huella(self) -> str:
        """Resumen de los datos de la transferencia.

        se guarda junto a la clave de idempotencia para saber si un reintento
        trae los mismos datos o datos distintos
        """
        canonico = json.dumps(
            {
                "origen": self.cuenta_origen,
                "destino": self.cuenta_destino,
                "monto": formatear(self.monto),
                "moneda": self.moneda,
            },
            sort_keys=True,
        )
        return hashlib.sha256(canonico.encode()).hexdigest()


@dataclass(frozen=True)
class ResultadoTransferencia:
    estado_http: int
    cuerpo: dict
    reproducida: bool  # true cuando se devuelve la respuesta de un intento anterior


def _validar_reglas_sin_bd(solicitud: SolicitudTransferencia) -> None:
    """Validaciones que se pueden hacer sin ir a la BD."""
    if solicitud.monto < MONTO_MINIMO:
        raise ErrorApi(422, "MONTO_MENOR_AL_MINIMO", f"El monto mínimo es {formatear(MONTO_MINIMO)}.")
    if solicitud.monto > MONTO_MAXIMO:
        raise ErrorApi(422, "MONTO_MAYOR_AL_MAXIMO", f"El monto máximo por transacción es {formatear(MONTO_MAXIMO)}.")
    if solicitud.cuenta_origen == solicitud.cuenta_destino:
        raise ErrorApi(422, "MISMA_CUENTA", "No se puede transferir a la misma cuenta.")


def ejecutar_transferencia(
    conexion: sqlite3.Connection, usuario: str, solicitud: SolicitudTransferencia, clave_idempotencia: str
) -> ResultadoTransferencia:
    _validar_reglas_sin_bd(solicitud)
    huella = solicitud.huella()

    # se bloquea la BD antes de leer el saldo, así si llegan dos transferencias
    # al mismo tiempo la segunda espera y ve el saldo ya descontado
    conexion.execute("BEGIN IMMEDIATE")
    try:
        # se busca si este usuario ya usó esta clave
        anterior = conexion.execute(
            "SELECT request_hash, status_code, response_body FROM idempotency_keys WHERE owner = ? AND key = ?",
            (usuario, clave_idempotencia),
        ).fetchone()
        if anterior is not None:
            conexion.execute("ROLLBACK")
            if anterior["request_hash"] != huella:
                raise ErrorApi(
                    422,
                    "CLAVE_IDEMPOTENCIA_REUTILIZADA",
                    "La Idempotency-Key ya se usó con datos distintos. Genera una clave nueva.",
                )
            return ResultadoTransferencia(
                anterior["status_code"], json.loads(anterior["response_body"]), reproducida=True
            )

        # se valida que la cuenta origen sea del usuario, que el destino exista y la moneda
        origen = conexion.execute(
            "SELECT owner, currency, balance_cents FROM accounts WHERE account_id = ?",
            (solicitud.cuenta_origen,),
        ).fetchone()
        if origen is None or origen["owner"] != usuario:
            # misma respuesta si no existe o si es de otro, para no revelar qué cuentas existen
            raise ErrorApi(403, "CUENTA_NO_AUTORIZADA", "La cuenta origen no pertenece al usuario autenticado.")
        destino = conexion.execute(
            "SELECT currency FROM accounts WHERE account_id = ?", (solicitud.cuenta_destino,)
        ).fetchone()
        if destino is None:
            raise ErrorApi(422, "CUENTA_DESTINO_NO_EXISTE", "La cuenta destino no existe.")
        if solicitud.moneda != origen["currency"] or origen["currency"] != destino["currency"]:
            raise ErrorApi(422, "MONEDA_NO_COINCIDE", "Las cuentas deben tener la misma moneda de la transferencia.")

        # se descuenta monto + comisión del origen
        comision = calcular_comision(solicitud.monto)
        total_centavos = a_centavos(solicitud.monto + comision)
        # el update solo descuenta si el saldo alcanza, si no alcanza no cambia ninguna fila
        debito = conexion.execute(
            "UPDATE accounts SET balance_cents = balance_cents - ? WHERE account_id = ? AND balance_cents >= ?",
            (total_centavos, solicitud.cuenta_origen, total_centavos),
        )
        if debito.rowcount != 1:
            raise ErrorApi(422, "SALDO_INSUFICIENTE", "Saldo insuficiente para cubrir el monto y la comisión.")
        conexion.execute(
            "UPDATE accounts SET balance_cents = balance_cents + ? WHERE account_id = ?",
            (a_centavos(solicitud.monto), solicitud.cuenta_destino),
        )

        # se guarda la transferencia y la clave juntas, o se guardan las dos o ninguna
        id_transferencia = str(uuid.uuid4())
        conexion.execute(
            """INSERT INTO transfers (transfer_id, from_account, to_account, amount_cents, fee_cents,
                                      currency, status, created_by, idempotency_key)
               VALUES (?, ?, ?, ?, ?, ?, 'COMPLETADA', ?, ?)""",
            (
                id_transferencia,
                solicitud.cuenta_origen,
                solicitud.cuenta_destino,
                a_centavos(solicitud.monto),
                a_centavos(comision),
                solicitud.moneda,
                usuario,
                clave_idempotencia,
            ),
        )
        fecha = conexion.execute(
            "SELECT created_at FROM transfers WHERE transfer_id = ?", (id_transferencia,)
        ).fetchone()["created_at"]
        saldo_nuevo = conexion.execute(
            "SELECT balance_cents FROM accounts WHERE account_id = ?", (solicitud.cuenta_origen,)
        ).fetchone()["balance_cents"]
        cuerpo = {
            "transfer_id": id_transferencia,
            "status": "COMPLETADA",
            "from_account": solicitud.cuenta_origen,
            "to_account": solicitud.cuenta_destino,
            "amount": formatear(solicitud.monto),
            "fee": formatear(comision),
            "total_debited": formatear(solicitud.monto + comision),
            "currency": solicitud.moneda,
            "from_balance_after": formatear(desde_centavos(saldo_nuevo)),
            "created_at": fecha,
        }
        conexion.execute(
            "INSERT INTO idempotency_keys (owner, key, request_hash, status_code, response_body) "
            "VALUES (?, ?, ?, ?, ?)",
            (usuario, clave_idempotencia, huella, 201, json.dumps(cuerpo)),
        )
        conexion.execute("COMMIT")
        return ResultadoTransferencia(201, cuerpo, reproducida=False)
    except BaseException:
        # si algo falla en el medio se deshace todo, no puede quedar un descuento a medias
        if conexion.in_transaction:
            conexion.execute("ROLLBACK")
        raise
