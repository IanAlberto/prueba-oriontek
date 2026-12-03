"""Contraseñas (PBKDF2) y tokens JWT."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

import jwt

_ITERACIONES = 200_000
_ALGORITMO = "HS256"


def generar_hash_clave(clave: str) -> str:
    sal = secrets.token_hex(16)
    resumen = hashlib.pbkdf2_hmac("sha256", clave.encode(), bytes.fromhex(sal), _ITERACIONES)
    return f"pbkdf2_sha256${_ITERACIONES}${sal}${resumen.hex()}"


def verificar_clave(clave: str, guardado: str) -> bool:
    try:
        _, iteraciones, sal, esperado = guardado.split("$")
    except ValueError:
        return False
    resumen = hashlib.pbkdf2_hmac("sha256", clave.encode(), bytes.fromhex(sal), int(iteraciones))
    # Comparación en tiempo constante: no revela cuántos caracteres coinciden.
    return hmac.compare_digest(resumen.hex(), esperado)


def crear_token(usuario: str, secreto: str, minutos_vigencia: int) -> str:
    ahora = datetime.now(UTC)
    datos = {"sub": usuario, "iat": ahora, "exp": ahora + timedelta(minutes=minutos_vigencia)}
    return jwt.encode(datos, secreto, algorithm=_ALGORITMO)


def decodificar_token(token: str, secreto: str) -> str | None:
    """Devuelve el usuario del token, o None si es inválido, está alterado o expiró."""
    try:
        datos = jwt.decode(token, secreto, algorithms=[_ALGORITMO], options={"require": ["sub", "exp"]})
    except jwt.PyJWTError:
        return None
    usuario = datos.get("sub")
    return usuario if isinstance(usuario, str) else None
