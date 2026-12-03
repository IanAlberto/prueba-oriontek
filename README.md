# Prueba técnica - Portal de Transferencias Inmediatas

Estrategia de calidad para un portal de transferencias: un sistema bajo prueba (SUT) pequeño y autocontenido, y a su alrededor pruebas de UI, API y base de datos, pruebas de carga con SLO, un pipeline para OCI y controles para trabajar con IA.

## Contenido

| Punto | Qué hay | Dónde |
|---|---|---|
| SUT | API FastAPI + SQLite + pantallas web | [`app/`](app/) |
| Reto 1 | Auditoría de la suite del junior | [`AUDIT.md`](AUDIT.md), [`auditoria/`](auditoria/) |
| Reto 2 | Pruebas Playwright: API + base de datos y pantallas (POM) | [`tests/`](tests/) |
| Reto 3 | Pruebas de carga con SLO e integridad | [`performance/`](performance/) |
| Reto 4 | Docker, pipeline de OCI y arquitectura | [`Dockerfile`](Dockerfile), [`docker-compose.yml`](docker-compose.yml), [`oci/`](oci/), [`OCI_CICD.md`](OCI_CICD.md) |
| Reto 5 | Reglas para agentes, gate automático y evals del clasificador de IA | [`AGENTS.md`](AGENTS.md), [`scripts/ai_harness_gate.py`](scripts/ai_harness_gate.py), [`tests/evals/`](tests/evals/), [`AI_HARNESS.md`](AI_HARNESS.md) |
| Reto 6 | Servidor MCP de QA y sus pruebas | [`mcp_server/`](mcp_server/), [`tests/mcp/`](tests/mcp/), [`MCP.md`](MCP.md) |

## Requisitos

- **Opción A (recomendada):** Docker Desktop con Docker Compose v2.
- **Opción B:** Python 3.12.

## Configuración

```bash
cp .env.example .env
```

Edita `.env` y cambia `SECRETO_JWT` y `CLAVE_USUARIOS_SEMILLA`. Para generar un secreto:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

`.env` nunca se sube a Git. Si falta algún secreto, ni el SUT ni Docker Compose arrancan.

## Opción A: todo con Docker

```bash
docker compose up -d --wait sut      # inicia el SUT y espera a que /salud responda
docker compose run --rm calidad      # Ruff: análisis estático
docker compose run --rm pruebas      # pytest en paralelo: API, pantallas, evals de IA y servidor MCP
docker compose run --rm pruebas python scripts/ai_harness_gate.py   # gate del AI Harness
docker compose run --rm carga        # Locust: carga + SLO + integridad
docker compose down -v               # apaga todo y borra la base de datos
```

El SUT queda en http://127.0.0.1:8000 (pantallas en `/login` y `/transfers`, documentación de la API en `/docs`).

## Opción B: entorno virtual de Python

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    ·    Linux/macOS: source .venv/bin/activate
pip install -r app/requirements.txt -r tests/requirements.txt -r performance/requirements.txt -r mcp_server/requirements.txt
playwright install chromium

uvicorn app.principal:app --port 8000       # en una terminal aparte
ruff check .
pytest -n auto
python scripts/ai_harness_gate.py
locust --config performance/locust.conf
```

Para correr solo una parte de las pruebas se usa la marca:

| Comando | Qué corre |
|---|---|
| `pytest -m api` | API con verificación en la base de datos |
| `pytest -m e2e` | Pantallas con Playwright |
| `pytest -m humo` | Lo básico, en pocos segundos |
| `pytest -m evals` | Evaluación del clasificador de IA (necesita el SUT) |
| `pytest -m mcp` | Servidor MCP (no necesita el SUT, usa su propia base de datos temporal) |

El gate revisa una carpeta con `--ruta`, por ejemplo `python scripts/ai_harness_gate.py --ruta auditoria --sin-humo` para ver todo lo que encuentra en el código del Reto 1.

## Servidor MCP

Copia [`mcp_server/mcp.example.json`](mcp_server/mcp.example.json) a la configuración de tu cliente MCP (Claude Desktop, Cursor, etc.) y cambia las rutas por las de tu computadora. El servidor corre por stdio y sus herramientas son de solo lectura. Los detalles están en [`MCP.md`](MCP.md).

## Usuarios de ejemplo

| Usuario | Cuentas |
|---|---|
| `usuario_qa_1` | DO-1001 (100,000.00 DOP), US-1002 (5,000.00 USD) |
| `usuario_qa_2` | DO-2002 (50,000.00 DOP), US-2003 (2,000.00 USD) |

La contraseña es el valor de `CLAVE_USUARIOS_SEMILLA` en tu `.env`. Las pruebas automáticas no usan estos usuarios: cada prueba crea los suyos.

## Variables de entorno

| Variable | Para qué | Valor por defecto |
|---|---|---|
| `SECRETO_JWT` | Firma de los tokens del SUT | obligatoria |
| `CLAVE_USUARIOS_SEMILLA` | Contraseña de los usuarios de ejemplo | obligatoria |
| `HABILITAR_SOPORTE_PRUEBAS` | Ruta que crea datos aislados por prueba. Nunca en producción. | `false` |
| `URL_BASE_SUT` | Dirección del SUT para las pruebas | `http://127.0.0.1:8000` |
| `RUTA_BD_SUT` | Base de datos que las pruebas leen en solo lectura | `datos/banco.db` |
| `TARGET_HOST` | Dirección del SUT para Locust | `http://127.0.0.1:8000` |
| `LOCUST_USERS` / `LOCUST_SPAWN_RATE` / `LOCUST_RUN_TIME` | Perfil de carga | `20` / `5` / `1m` |
| `SLO_P95_MS` / `SLO_TASA_ERROR_MAX` | Límites del gate de carga | `500` / `0.01` |
| `TIEMPO_LIMITE_S` | Segundos que Locust espera cada respuesta | `10` |
| `EVALS_PRECISION_MINIMA` / `EVALS_LATENCIA_MAXIMA_MS` | Límites de las evals del clasificador | `0.85` / `500` |
| `RUTA_REPORTES` | Carpeta de reportes que lee el servidor MCP | `reportes` |

## Reportes

Todo queda en `reportes/`:

| Archivo | Contenido |
|---|---|
| `reportes/junit/pytest.xml` | Resultados para el pipeline |
| `reportes/pytest/reporte.html` | Reporte para leer |
| `reportes/playwright/evidencias/` | Traza y captura **solo** de las pruebas que fallaron |
| `reportes/locust/reporte.html`, `locust_*.csv` | Resultados de la carga |
| `reportes/locust/resultado_slo.json` | Veredicto de los SLO y de la integridad |
| `reportes/evals/resultado.json` | Precisión del clasificador y detalle de cada caso |
| `reportes/gate/resultado.json` | Hallazgos del gate (en el pipeline) |
| `reportes/junit/ia_mcp.xml` | Resultados de evals y MCP (en el pipeline) |

Para ver una traza de Playwright: `playwright show-trace reportes/playwright/evidencias/<prueba>/trace.zip`.

## Decisiones de diseño

- **Nombres en español**, salvo lo que define el enunciado (archivos exigidos, rutas y campos de la API, tablas) y lo que exigen las herramientas (`Dockerfile`, `requirements.txt`, prefijo `test_`).
- **Las claves JSON van en inglés**, siguiendo el contrato del enunciado. Los valores, como códigos de error y mensajes, van en español.
- **Dinero:** `Decimal` en el código, texto en el JSON y centavos enteros en SQLite.
- **Cada prueba crea sus propios datos** con `/api/v1/soporte-pruebas/usuarios`, por eso la suite corre en paralelo y en cualquier orden.
