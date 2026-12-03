"""Pruebas de carga del portal de transferencias.

Simula personas usando el portal y al terminar revisa los SLO y que el dinero
haya quedado bien en la BD. Si algo no cumple, Locust termina con código 1.
"""

import json
import logging
import os
import random
import sqlite3
import uuid
from decimal import Decimal
from pathlib import Path

from locust import HttpUser, TaskSet, between, events, task
from locust.exception import StopUser

# configuración, se puede cambiar con variables de entorno
# (LOCUST_USERS, LOCUST_SPAWN_RATE y LOCUST_RUN_TIME las lee Locust directamente)
RAIZ = Path(__file__).resolve().parents[1]
HOST_OBJETIVO = os.environ.get("TARGET_HOST", "http://127.0.0.1:8000")
SLO_P95_MS = float(os.environ.get("SLO_P95_MS", "500"))
SLO_TASA_ERROR_MAX = float(os.environ.get("SLO_TASA_ERROR_MAX", "0.01"))
TIEMPO_LIMITE_S = float(os.environ.get("TIEMPO_LIMITE_S", "10"))
RUTA_BD = Path(os.environ.get("RUTA_BD_SUT", "datos/banco.db"))
if not RUTA_BD.is_absolute():
    RUTA_BD = RAIZ / RUTA_BD
RUTA_RESULTADO = RAIZ / "reportes" / "locust" / "resultado_slo.json"

# las peticiones que preparan datos llevan este prefijo para no contarlas en los SLO
PREPARACION = "[preparación]"

DESCRIPCIONES = [
    "Pago factura de luz Edeeste",
    "Pago de nómina quincena",
    "Compra en supermercado",
    "Regalo de cumpleaños para mamá",
    "Transferencia a amigo",
    "Pago a proveedor",
]

registro = logging.getLogger("carga")

# contadores importantes propios de la prueba, para poder evaluar los SLO al final

errores_de_servidor = 0
reintentos_correctos = 0
reintentos_incorrectos = 0


def _monto_aleatorio() -> str:
    # entre 1.00 y 500.00, se arma con Decimal
    return str(Decimal(random.randint(100, 50000)) / 100)


class FlujoBancario(TaskSet):
    """Lo que hace una persona en el portal. Los pesos de @task son el % de veces que hace cada cosa."""

    def on_start(self) -> None:
        # cada usuario virtual crea su propio cliente con dos cuentas, así no comparte datos con nadie
        # y con saldo alto para evitar quedarse sin saldo durante la prueba.
        creado = self.client.post(
            "/api/v1/soporte-pruebas/usuarios",
            json={"accounts": [{"currency": "DOP", "balance": "1000000.00"}, {"currency": "DOP", "balance": "0.00"}]},
            name=f"{PREPARACION} crear usuario",
            timeout=TIEMPO_LIMITE_S,
        )
        if creado.status_code != 201:
            registro.error("No se pudo crear el usuario de prueba: %s %s", creado.status_code, creado.text[:200])
            raise StopUser()
        datos = creado.json()
        self.origen = datos["accounts"][0]["account_id"]
        self.destino = datos["accounts"][1]["account_id"]

        # Loguear a cada usuario virtual y guardar el token.
        login = self.client.post(
            "/api/v1/auth/login",
            json={"username": datos["username"], "password": datos["password"]},
            name=f"{PREPARACION} login",
            timeout=TIEMPO_LIMITE_S,
        )
        if login.status_code != 200:
            registro.error("No se pudo iniciar sesión: %s %s", login.status_code, login.text[:200])
            raise StopUser()
        self.encabezados = {"Authorization": f"Bearer {login.json()['access_token']}"}

        # datos de la última transferencia, para poder reintentarla con la misma clave
        self.ultima_clave = None
        self.ultimo_cuerpo = None
        self.ultimo_id = None

    @task(65)
    def consultar_saldo(self) -> None:
        """Consulta el saldo de la cuenta origen y valida que la respuesta sea correcta
        tanto codigo de estatus como body."""
        with self.client.get(
            f"/api/v1/accounts/{self.origen}",
            headers=self.encabezados,
            name="GET /api/v1/accounts/[id]",
            timeout=TIEMPO_LIMITE_S,
            catch_response=True,
        ) as respuesta:
            if respuesta.status_code != 200:
                respuesta.failure(f"Estado {respuesta.status_code}: {respuesta.text[:200]}")
            elif "balance" not in respuesta.json():
                respuesta.failure("La respuesta no trae el saldo")

    @task(25)
    def transferir(self) -> None:
        # Defini una llave propia para cada transferencia nueva
        clave = str(uuid.uuid4())
        cuerpo = {
            "from_account": self.origen,
            "to_account": self.destino,
            "amount": _monto_aleatorio(),
            "currency": "DOP",
        }
        encabezados = dict(self.encabezados)
        encabezados["Idempotency-Key"] = clave
        with self.client.post(
            "/api/v1/transfers",
            json=cuerpo,
            headers=encabezados,
            name="POST /api/v1/transfers (nueva)",
            timeout=TIEMPO_LIMITE_S,
            catch_response=True,
        ) as respuesta:
            if respuesta.status_code != 201:
                respuesta.failure(f"Estado {respuesta.status_code}: {respuesta.text[:200]}")
                return
            self.ultima_clave = clave
            self.ultimo_cuerpo = cuerpo
            self.ultimo_id = respuesta.json()["transfer_id"]

    @task(5)
    def reintentar_con_misma_clave(self) -> None:
        """Se simula que la app reintente con la misma clave de idempotencia y los mismos datos,
        y la API debe devolver la misma transferencia, no crear otra."""
        global reintentos_correctos, reintentos_incorrectos
        # si todavía no hay ninguna transferencia que reintentar, se hace una nueva
        if self.ultima_clave is None:
            self.transferir()
            return
        encabezados = dict(self.encabezados)
        encabezados["Idempotency-Key"] = self.ultima_clave
        with self.client.post(
            "/api/v1/transfers",
            json=self.ultimo_cuerpo,
            headers=encabezados,
            name="POST /api/v1/transfers (reintento)",
            timeout=TIEMPO_LIMITE_S,
            catch_response=True,
        ) as respuesta:
            # el reintento debe devolver la misma transferencia, no crear otra
            if (
                respuesta.status_code == 201
                and respuesta.headers.get("Idempotencia-Reproducida") == "true"
                and respuesta.json()["transfer_id"] == self.ultimo_id
            ):
                reintentos_correctos += 1
            else:
                reintentos_incorrectos += 1
                respuesta.failure(f"El reintento no devolvió la transferencia original: {respuesta.text[:200]}")

    @task(5)
    def clasificar(self) -> None:
        with self.client.post(
            "/api/v1/ai/classify-transfer",
            json={"description": random.choice(DESCRIPCIONES), "amount": _monto_aleatorio()},
            headers=self.encabezados,
            name="POST /api/v1/ai/classify-transfer",
            timeout=TIEMPO_LIMITE_S,
            catch_response=True,
        ) as respuesta:
            # valida que la respuesta traiga exactamente los 4 campos del contrato
            if respuesta.status_code != 200:
                respuesta.failure(f"Estado {respuesta.status_code}")
            elif set(respuesta.json()) != {"category", "risk_level", "confidence", "reason"}:
                respuesta.failure("La respuesta no cumple el esquema")


class ClienteBancario(HttpUser):
    host = HOST_OBJETIVO
    tasks = [FlujoBancario]
    # Se define tiempo estimado entre que se realiza cada accion (lo que hace el usuario virtual)
    wait_time = between(0.5, 1.5)


# eventos de Locust
@events.init.add_listener
def _preparar_carpeta_de_reportes(**_) -> None:
    (RAIZ / "reportes" / "locust").mkdir(parents=True, exist_ok=True)


@events.request.add_listener
def _contar_errores_de_servidor(response, exception, **_) -> None:
    # se cuentan aparte los errores del servidor: 5xx o sin respuesta (tiempo agotado, conexión caída)
    global errores_de_servidor
    sin_respuesta = response is None or response.status_code == 0
    if sin_respuesta or response.status_code >= 500:
        errores_de_servidor += 1


def _verificar_integridad() -> dict:
    """Se valida la informacion en la BD: saldos negativos y transferencias duplicadas con la misma clave."""
    if not RUTA_BD.exists():
        return {"verificada": False, "motivo": f"No existe la base de datos {RUTA_BD}"}
    conexion = sqlite3.connect(f"{RUTA_BD.as_uri()}?mode=ro", uri=True)
    try:
        negativos = conexion.execute("SELECT COUNT(*) FROM accounts WHERE balance_cents < 0").fetchone()[0]
        # claves que aparecen en más de una transferencia del mismo usuario
        duplicadas = conexion.execute(
            """SELECT COUNT(*) FROM (
                   SELECT created_by, idempotency_key FROM transfers
                   GROUP BY created_by, idempotency_key HAVING COUNT(*) > 1
               )"""
        ).fetchone()[0]
    finally:
        conexion.close()
    return {"verificada": True, "cuentas_con_saldo_negativo": negativos, "claves_con_debito_duplicado": duplicadas}


@events.quitting.add_listener
def _evaluar_slo_e_integridad(environment, **_) -> None:
    # se toman solo las peticiones del negocio, las de preparación no son tráfico de clientes
    endpoints = [e for e in environment.stats.entries.values() if not e.name.startswith(PREPARACION)]
    peticiones = sum(e.num_requests for e in endpoints)
    fallos = sum(e.num_failures for e in endpoints)
    tasa_error = fallos / peticiones if peticiones else 0
    p95_por_endpoint = {e.name: e.get_response_time_percentile(0.95) or 0 for e in endpoints}
    integridad = _verificar_integridad()

    # el p95 se revisa en cada endpoint
    verificaciones = {
        "hubo_trafico": peticiones > 0,
        "p95_bajo_el_limite_en_cada_endpoint": all(p95 < SLO_P95_MS for p95 in p95_por_endpoint.values()),
        "tasa_de_error_bajo_el_limite": tasa_error < SLO_TASA_ERROR_MAX,
        "integridad_verificada": integridad["verificada"],
        "sin_saldos_negativos": integridad.get("cuentas_con_saldo_negativo") == 0,
        "sin_debitos_duplicados": integridad.get("claves_con_debito_duplicado") == 0,
        "reintentos_devuelven_la_original": reintentos_incorrectos == 0,
    }
    aprobado = all(verificaciones.values())

    resultado = {
        "aprobado": aprobado,
        "limites": {"p95_ms": SLO_P95_MS, "tasa_error_max": SLO_TASA_ERROR_MAX},
        "verificaciones": verificaciones,
        "metricas": {
            "peticiones": peticiones,
            "fallos": fallos,
            "tasa_error": round(tasa_error, 4),
            "errores_de_servidor_5xx_o_sin_respuesta": errores_de_servidor,
            "p95_ms_por_endpoint": p95_por_endpoint,
            "reintentos_correctos": reintentos_correctos,
        },
        "integridad": integridad,
    }
    texto = json.dumps(resultado, indent=2, ensure_ascii=False)
    RUTA_RESULTADO.write_text(texto, encoding="utf-8")
    registro.info("Resultado de SLO e integridad:\n%s", texto)

    # si algo no cumple, código de salida 1 para que el pipeline se detenga
    if not aprobado:
        fallidas = [nombre for nombre, cumple in verificaciones.items() if not cumple]
        registro.error("SLO o integridad NO cumplidos: %s", ", ".join(fallidas))
        environment.process_exit_code = 1
