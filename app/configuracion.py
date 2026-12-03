"""Configuración leída de variables de entorno (o de un archivo .env local).

No hay secretos por defecto: si falta SECRETO_JWT o CLAVE_USUARIOS_SEMILLA,
la aplicación no arranca. Así nunca se despliega con un secreto de ejemplo.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Configuracion(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    secreto_jwt: str = Field(min_length=32)
    minutos_vigencia_jwt: int = Field(default=30, gt=0)
    ruta_bd: Path = Path("datos/banco.db")
    clave_usuarios_semilla: str = Field(min_length=8)
    # Ruta de apoyo para crear datos aislados por prueba. Solo en ambientes de QA.
    habilitar_soporte_pruebas: bool = False


@lru_cache
def obtener_configuracion() -> Configuracion:
    return Configuracion()
