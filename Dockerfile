# Defini un solo Dockerfile con dos imágenes:
# sut: la mini app del banco
# pruebas: Playwright, Locust y demás herramientas de calidad
# las dos salen de la misma base y las dependencias tienen versión fija para que sea reproducible
# Esto para hacer mas facil su ejecucion y validar los resultados

ARG VERSION_PYTHON=3.12

FROM python:${VERSION_PYTHON}-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /proyecto


# imagen del SUT
FROM base AS sut
# Instalamos los paquetes del requirements
COPY app/requirements.txt app/requirements.txt
RUN pip install -r app/requirements.txt
COPY app/ app/
# se crea un usuario sin privilegios para que la app no corra como root
RUN useradd --create-home --uid 10001 banco \
    && mkdir -p datos \
    && chown banco:banco datos
USER banco
EXPOSE 8000
# Para validar que el sistema este arriba hago un revision del SUT antes  de empezar las pruebas
# si /salud no responde bien, urlopen lanza un error y el chequeo falla
HEALTHCHECK --interval=5s --timeout=3s --start-period=5s --retries=12 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/salud', timeout=2)"
CMD ["uvicorn", "app.principal:app", "--host", "0.0.0.0", "--port", "8000"]


# imagen de pruebas
FROM base AS pruebas
COPY tests/requirements.txt tests/requirements.txt
COPY performance/requirements.txt performance/requirements.txt
COPY mcp_server/requirements.txt mcp_server/requirements.txt
# se debe instalar libatomic1 para que arranque el node que trae Playwright (la imagen slim no lo tiene)
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install -r tests/requirements.txt -r performance/requirements.txt -r mcp_server/requirements.txt \
    && playwright install --with-deps chromium
COPY . .
CMD ["pytest", "-n", "auto"]
