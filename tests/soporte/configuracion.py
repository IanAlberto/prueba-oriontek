"""
Configuracion de las pruebas. Permite ejecutar las pruebas contra diferentes entornos,
solo hay que cambiar las variables del env
"""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# obtenemos la ruta de la carpeta del proyecto
ruta = Path(__file__).resolve().parents[2]


# Define las variables de entorno para las pruebas
@dataclass(frozen=True)
class ConfiguracionPruebas:
    url_base: str
    ruta_bd: Path
    tiempo_limite_ms: int


"""definimos las ruta de la base de datos y la url base del SUT asi como el
   tiempo limite de las pruebas(esto nos servira para los waits)"""


def cargar_configuracion() -> ConfiguracionPruebas:
    load_dotenv(ruta / ".env")
    ruta_bd = Path(os.environ.get("RUTA_BD_SUT", "datos/banco.db"))
    if not ruta_bd.is_absolute():
        ruta_bd = ruta / ruta_bd
    return ConfiguracionPruebas(
        url_base=os.environ.get("URL_BASE_SUT", "http://127.0.0.1:8000"),
        ruta_bd=ruta_bd,
        tiempo_limite_ms=int(os.environ.get("TIEMPO_LIMITE_MS", "10000")),
    )
