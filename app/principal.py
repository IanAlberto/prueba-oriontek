"""API REST y páginas web del SUT.

Las rutas /login, /transfers y /api/v1/..., y los campos JSON, los define el enunciado
y se mantienen tal cual.
"""

import logging
import secrets
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from app import clasificador
from app.base_datos import conectar, inicializar_bd
from app.configuracion import Configuracion, obtener_configuracion
from app.dinero import PATRON_MONTO, a_centavos, convertir_monto, desde_centavos, formatear
from app.errores import ErrorApi
from app.seguridad import crear_token, decodificar_token, generar_hash_clave, verificar_clave
from app.transferencias import SolicitudTransferencia, ejecutar_transferencia

registro = logging.getLogger("sut")
DIRECTORIO_ESTATICOS = Path(__file__).parent / "estaticos"
PATRON_CUENTA = r"^[A-Z]{2}-[A-Z0-9]{2,12}$"


# modelos (contratos)
class ModeloEstricto(BaseModel):
    # extra="forbid": un campo desconocido es un error, no se ignora en silencio.
    model_config = ConfigDict(extra="forbid")


class SolicitudLogin(ModeloEstricto):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class RespuestaLogin(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 - no es un secreto: es el tipo de token estándar de OAuth2
    expires_in: int


class CuerpoTransferencia(ModeloEstricto):
    from_account: str = Field(pattern=PATRON_CUENTA)
    to_account: str = Field(pattern=PATRON_CUENTA)
    amount: str = Field(pattern=PATRON_MONTO, description="Monto como texto, máximo 2 decimales")
    currency: Literal["DOP", "USD"]


class CuerpoClasificacion(ModeloEstricto):
    description: str = Field(min_length=1, max_length=500)
    amount: str = Field(pattern=PATRON_MONTO)


class RespuestaClasificacion(BaseModel):
    category: Literal["UTILITIES", "PAYROLL", "P2P", "MERCHANT", "SUSPICIOUS", "BLOCKED"]
    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str


class CuentaDePrueba(ModeloEstricto):
    currency: Literal["DOP", "USD"]
    balance: str = Field(pattern=PATRON_MONTO)


class SolicitudUsuarioDePrueba(ModeloEstricto):
    accounts: list[CuentaDePrueba] = Field(min_length=1, max_length=5)


# ---------------------------------------------------------------- dependencias
def obtener_conexion(
    configuracion: Annotated[Configuracion, Depends(obtener_configuracion)],
) -> Iterator[sqlite3.Connection]:
    conexion = conectar(configuracion.ruta_bd)
    try:
        yield conexion
    finally:
        conexion.close()


_portador = HTTPBearer(
    auto_error=False,
    bearerFormat="JWT",
    description="Pega aquí solo el valor de access_token que devuelve POST /api/v1/auth/login (sin la palabra Bearer).",
)


def usuario_actual(
    credenciales: Annotated[HTTPAuthorizationCredentials | None, Depends(_portador)],
    configuracion: Annotated[Configuracion, Depends(obtener_configuracion)],
) -> str:
    if credenciales is None:
        raise ErrorApi(401, "NO_AUTENTICADO", "Falta el token de autenticación.")
    usuario = decodificar_token(credenciales.credentials, configuracion.secreto_jwt)
    if usuario is None:
        raise ErrorApi(401, "TOKEN_INVALIDO", "Token inválido o expirado.")
    return usuario


Conexion = Annotated[sqlite3.Connection, Depends(obtener_conexion)]
Usuario = Annotated[str, Depends(usuario_actual)]


# ---------------------------------------------------------------- aplicación
@asynccontextmanager
async def ciclo_de_vida(_: FastAPI):
    configuracion = obtener_configuracion()
    inicializar_bd(configuracion.ruta_bd, configuracion.clave_usuarios_semilla)
    yield


DESCRIPCION_API = """
API del sistema bajo prueba (SUT) de la prueba técnica.

**Cómo autenticarse en esta página**

1. Abre `POST /api/v1/auth/login`, pulsa **Try it out** y envía tu usuario y contraseña.
2. Copia el valor de `access_token` de la respuesta.
3. Pulsa el botón **Authorize** (arriba a la derecha), pega el token y confirma.
4. Los endpoints con candado ya enviarán el header `Authorization: Bearer <token>` automáticamente.

El token no aparece como un campo dentro de cada endpoint: se configura una sola vez con **Authorize**.
"""

app = FastAPI(
    title="Portal de Transferencias Inmediatas (SUT)",
    version="1.0.0",
    description=DESCRIPCION_API,
    lifespan=ciclo_de_vida,
)
app.mount("/estaticos", StaticFiles(directory=DIRECTORIO_ESTATICOS), name="estaticos")


@app.exception_handler(ErrorApi)
async def _manejar_error_api(_: Request, error: ErrorApi) -> JSONResponse:
    return JSONResponse(status_code=error.estado_http, content=error.cuerpo())


MENSAJES_POR_CAMPO = {
    "amount": "Monto inválido: usa un número positivo con hasta 2 decimales (ej. 250.50).",
    "currency": "Moneda no soportada. Usa DOP o USD.",
    "from_account": "La cuenta origen no tiene un formato válido.",
    "to_account": "La cuenta destino no tiene un formato válido.",
    "description": "La descripción es obligatoria y admite hasta 500 caracteres.",
}


@app.exception_handler(RequestValidationError)
async def _manejar_error_validacion(_: Request, error: RequestValidationError) -> JSONResponse:
    primero = error.errors()[0] if error.errors() else {}
    campo = str(primero.get("loc", ["", ""])[-1])
    mensaje = MENSAJES_POR_CAMPO.get(campo, "La solicitud no tiene el formato esperado.")
    return JSONResponse(
        status_code=422, content={"error": {"code": "ERROR_VALIDACION", "message": mensaje, "field": campo}}
    )


@app.exception_handler(Exception)
async def _manejar_error_inesperado(_: Request, error: Exception) -> JSONResponse:
    # El detalle queda en el log del servidor, pero nunca se envía al cliente.
    registro.exception("Error no controlado", exc_info=error)
    return JSONResponse(
        status_code=500, content={"error": {"code": "ERROR_INTERNO", "message": "Error interno. Intenta más tarde."}}
    )


# ---------------------------------------------------------------- páginas web
@app.get("/", include_in_schema=False)
def raiz() -> RedirectResponse:
    return RedirectResponse("/login")


@app.get("/login", include_in_schema=False)
def pagina_login() -> FileResponse:
    return FileResponse(DIRECTORIO_ESTATICOS / "inicio_sesion.html")


@app.get("/transfers", include_in_schema=False)
def pagina_transferencias() -> FileResponse:
    return FileResponse(DIRECTORIO_ESTATICOS / "transferencias.html")


# ---------------------------------------------------------------- API
@app.get("/salud", tags=["operación"])
def salud(conexion: Conexion) -> dict:
    conexion.execute("SELECT 1").fetchone()
    return {"status": "ok"}


@app.post("/api/v1/auth/login", response_model=RespuestaLogin, tags=["autenticación"])
def login(
    cuerpo: SolicitudLogin,
    conexion: Conexion,
    configuracion: Annotated[Configuracion, Depends(obtener_configuracion)],
) -> RespuestaLogin:
    fila = conexion.execute("SELECT password_hash FROM users WHERE username = ?", (cuerpo.username,)).fetchone()
    # Mismo mensaje si el usuario no existe o si la contraseña es incorrecta: no permite enumerar usuarios.
    if fila is None or not verificar_clave(cuerpo.password, fila["password_hash"]):
        raise ErrorApi(401, "CREDENCIALES_INVALIDAS", "Usuario o contraseña incorrectos.")
    token = crear_token(cuerpo.username, configuracion.secreto_jwt, configuracion.minutos_vigencia_jwt)
    return RespuestaLogin(access_token=token, expires_in=configuracion.minutos_vigencia_jwt * 60)


@app.get("/api/v1/accounts", tags=["cuentas"])
def mis_cuentas(usuario: Usuario, conexion: Conexion) -> dict:
    """Cuentas del usuario autenticado (la UI las usa para llenar la cuenta origen)."""
    filas = conexion.execute(
        "SELECT account_id, currency, balance_cents FROM accounts WHERE owner = ? ORDER BY account_id", (usuario,)
    ).fetchall()
    return {
        "username": usuario,
        "accounts": [
            {
                "account_id": f["account_id"],
                "currency": f["currency"],
                "balance": formatear(desde_centavos(f["balance_cents"])),
            }
            for f in filas
        ],
    }


@app.get("/api/v1/accounts/{account_id}", tags=["cuentas"])
def consultar_cuenta(account_id: str, usuario: Usuario, conexion: Conexion) -> dict:
    cuenta = conexion.execute(
        "SELECT owner, currency, balance_cents FROM accounts WHERE account_id = ?", (account_id,)
    ).fetchone()
    if cuenta is None or cuenta["owner"] != usuario:
        raise ErrorApi(403, "CUENTA_NO_AUTORIZADA", "La cuenta no pertenece al usuario autenticado.")
    historial = conexion.execute(
        """SELECT transfer_id, from_account, to_account, amount_cents, fee_cents, currency, created_at
           FROM transfers WHERE from_account = ? OR to_account = ?
           ORDER BY created_at DESC, rowid DESC LIMIT 10""",
        (account_id, account_id),
    ).fetchall()
    return {
        "account_id": account_id,
        "currency": cuenta["currency"],
        "balance": formatear(desde_centavos(cuenta["balance_cents"])),
        "recent_transfers": [
            {
                "transfer_id": t["transfer_id"],
                "direction": "DEBITO" if t["from_account"] == account_id else "CREDITO",
                "counterparty": t["to_account"] if t["from_account"] == account_id else t["from_account"],
                "amount": formatear(desde_centavos(t["amount_cents"])),
                "fee": formatear(desde_centavos(t["fee_cents"])) if t["from_account"] == account_id else "0.00",
                "currency": t["currency"],
                "created_at": t["created_at"],
            }
            for t in historial
        ],
    }


@app.post("/api/v1/transfers", status_code=201, tags=["transferencias"])
def crear_transferencia(
    cuerpo: CuerpoTransferencia,
    usuario: Usuario,
    conexion: Conexion,
    clave_idempotencia: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> JSONResponse:
    if not clave_idempotencia:
        raise ErrorApi(400, "CLAVE_IDEMPOTENCIA_REQUERIDA", "El header Idempotency-Key es obligatorio.")
    try:
        clave = str(uuid.UUID(clave_idempotencia))
    except ValueError:
        raise ErrorApi(400, "CLAVE_IDEMPOTENCIA_INVALIDA", "El header Idempotency-Key debe ser un UUID.") from None

    solicitud = SolicitudTransferencia(
        cuerpo.from_account, cuerpo.to_account, convertir_monto(cuerpo.amount), cuerpo.currency
    )
    resultado = ejecutar_transferencia(conexion, usuario, solicitud, clave)
    return JSONResponse(
        status_code=resultado.estado_http,
        content=resultado.cuerpo,
        headers={"Idempotencia-Reproducida": "true" if resultado.reproducida else "false"},
    )


@app.post("/api/v1/ai/classify-transfer", response_model=RespuestaClasificacion, tags=["ia"])
def clasificar_transferencia(cuerpo: CuerpoClasificacion, _: Usuario) -> RespuestaClasificacion:
    resultado = clasificador.clasificar(cuerpo.description, convertir_monto(cuerpo.amount))
    # response_model valida la salida: si el clasificador devolviera algo fuera del
    # esquema, falla en el servidor en lugar de enviar un JSON inválido.
    return RespuestaClasificacion(
        category=resultado.categoria,
        risk_level=resultado.nivel_riesgo,
        confidence=resultado.confianza,
        reason=resultado.razon,
    )


# ---------------------------------------------------------------- apoyo a pruebas (solo QA)
if obtener_configuracion().habilitar_soporte_pruebas:

    @app.post("/api/v1/soporte-pruebas/usuarios", status_code=201, tags=["soporte de pruebas"])
    def crear_usuario_de_prueba(cuerpo: SolicitudUsuarioDePrueba, conexion: Conexion) -> dict:
        """Crea un usuario con cuentas propias y saldo conocido para UNA prueba.

        Permite que cada prueba tenga datos aislados y que la suite corra en paralelo.
        La ruta solo existe si HABILITAR_SOPORTE_PRUEBAS=true; en producción devuelve 404.
        """
        usuario = f"prueba_{secrets.token_hex(4)}"
        clave = secrets.token_urlsafe(16)
        prefijo = {"DOP": "DO", "USD": "US"}
        cuentas = [
            (
                f"{prefijo[c.currency]}-T{secrets.token_hex(4).upper()}",
                c.currency,
                a_centavos(convertir_monto(c.balance)),
            )
            for c in cuerpo.accounts
        ]
        # el hash es lento a propósito, por eso se calcula antes de bloquear la BD
        # si se calcula con la BD bloqueada, las pruebas en paralelo hacen fila y llegan al timeout
        hash_clave = generar_hash_clave(clave)
        conexion.execute("BEGIN IMMEDIATE")
        try:
            conexion.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)", (usuario, hash_clave))
            conexion.executemany(
                "INSERT INTO accounts (account_id, owner, currency, balance_cents) VALUES (?, ?, ?, ?)",
                [(id_cuenta, usuario, moneda, centavos) for id_cuenta, moneda, centavos in cuentas],
            )
            conexion.execute("COMMIT")
        except BaseException:
            # si algo falla se deshace todo, no puede quedar un usuario sin cuentas
            conexion.execute("ROLLBACK")
            raise
        return {
            "username": usuario,
            "password": clave,
            "accounts": [
                {"account_id": a, "currency": m, "balance": formatear(desde_centavos(c))} for a, m, c in cuentas
            ],
        }
