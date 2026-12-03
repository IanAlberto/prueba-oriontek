"""Persistencia en SQLite: esquema, conexión y datos semilla.

Los nombres de tablas (accounts, transfers, idempotency_keys) los define el enunciado;
las columnas siguen el mismo idioma para que el esquema sea consistente.
"""

import sqlite3
from pathlib import Path

from app.seguridad import generar_hash_clave

ESQUEMA = """
CREATE TABLE IF NOT EXISTS users (
    username      TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    account_id    TEXT PRIMARY KEY,
    owner         TEXT NOT NULL REFERENCES users(username),
    currency      TEXT NOT NULL CHECK (currency IN ('DOP', 'USD')),
    -- Última línea de defensa: la base de datos rechaza cualquier saldo negativo.
    balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0)
);

CREATE TABLE IF NOT EXISTS transfers (
    transfer_id     TEXT PRIMARY KEY,
    from_account    TEXT NOT NULL REFERENCES accounts(account_id),
    to_account      TEXT NOT NULL REFERENCES accounts(account_id),
    amount_cents    INTEGER NOT NULL CHECK (amount_cents > 0),
    fee_cents       INTEGER NOT NULL CHECK (fee_cents >= 0),
    currency        TEXT NOT NULL,
    status          TEXT NOT NULL,
    created_by      TEXT NOT NULL REFERENCES users(username),
    idempotency_key TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    -- Una misma clave de idempotencia nunca puede producir dos débitos.
    UNIQUE (created_by, idempotency_key)
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    owner         TEXT NOT NULL REFERENCES users(username),
    key           TEXT NOT NULL,
    request_hash  TEXT NOT NULL,
    status_code   INTEGER NOT NULL,
    response_body TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (owner, key)
);

CREATE INDEX IF NOT EXISTS ix_transfers_from ON transfers(from_account, created_at);
CREATE INDEX IF NOT EXISTS ix_transfers_to   ON transfers(to_account, created_at);
"""

# Usuarios y cuentas fijas para la demostración y la UI. Las pruebas automáticas
# crean sus propios datos aislados (ver /api/v1/soporte-pruebas/usuarios).
CUENTAS_SEMILLA = [
    # (usuario, cuenta, moneda, saldo en centavos)
    ("usuario_qa_1", "DO-1001", "DOP", 10_000_000),  # 100,000.00 DOP
    ("usuario_qa_1", "US-1002", "USD", 500_000),  # 5,000.00 USD
    ("usuario_qa_2", "DO-2002", "DOP", 5_000_000),  # 50,000.00 DOP
    ("usuario_qa_2", "US-2003", "USD", 200_000),  # 2,000.00 USD
]


def conectar(ruta_bd: Path) -> sqlite3.Connection:
    # isolation_level=None: controlamos las transacciones a mano con BEGIN IMMEDIATE.
    conexion = sqlite3.connect(ruta_bd, timeout=10, isolation_level=None, check_same_thread=False)
    conexion.row_factory = sqlite3.Row
    conexion.execute("PRAGMA foreign_keys = ON")
    conexion.execute("PRAGMA busy_timeout = 10000")
    return conexion


def inicializar_bd(ruta_bd: Path, clave_semilla: str) -> None:
    ruta_bd.parent.mkdir(parents=True, exist_ok=True)
    conexion = conectar(ruta_bd)
    try:
        # WAL permite lecturas concurrentes mientras otra conexión escribe.
        conexion.execute("PRAGMA journal_mode = WAL")
        conexion.executescript(ESQUEMA)
        if conexion.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            conexion.execute("BEGIN IMMEDIATE")
            for usuario in sorted({fila[0] for fila in CUENTAS_SEMILLA}):
                conexion.execute(
                    "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                    (usuario, generar_hash_clave(clave_semilla)),
                )
            conexion.executemany(
                "INSERT INTO accounts (owner, account_id, currency, balance_cents) VALUES (?, ?, ?, ?)",
                CUENTAS_SEMILLA,
            )
            conexion.execute("COMMIT")
    finally:
        conexion.close()
