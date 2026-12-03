# OCI_CICD.md — Cómo implementaría este pipeline en Oracle Cloud

El pipeline está en [`oci/build_spec.yaml`](oci/build_spec.yaml) y usa las mismas imágenes de [`docker-compose.yml`](docker-compose.yml). Lo que corre en mi computadora es exactamente lo que corre en OCI.

```
Repositorio (OCI Code Repo / GitHub)
        │  push o pull request
        ▼
OCI DevOps Build Pipeline ──► runner en subred privada (VCN QA)
   1 Lint & Static Checks          │  lee secretos ──► OCI Vault
   2 Build & Start SUT (/salud)    │
   3 Playwright API + E2E          │
   4 Locust + SLO Gate             │
   5 AI Harness & MCP Gate         │
   6 Publish Artifacts ────────────┼──► Object Storage (reportes, 30 días)
        │                          └──► OCIR (imagen del SUT)
        ▼
Deliver Artifacts ──► Deploy a QA solo si todo pasó
```

## 1. Secretos y autenticación

**Regla: ningún secreto vive en el repositorio ni en variables de texto plano.**

- **OCI Vault** guarda `SECRETO_JWT` y `CLAVE_USUARIOS_SEMILLA`. En el `build_spec.yaml` solo aparece el OCID del secreto (`vaultVariables`); el valor se lee en el momento de la ejecución y nunca queda en los logs.
- **Sin llaves de API.** El pipeline se autentica con **Resource Principal**: OCI le da una identidad al propio pipeline. Si en lugar del runner administrado se usa un runner propio en **OCI Compute**, se usa **Instance Principal**, que es lo mismo para una VM.
- **Dynamic Groups** agrupan esas identidades, y las **políticas IAM** les dan solo lo necesario:

```
# Dynamic Group "dg-pipeline-qa"
ALL {resource.type = 'devopsbuildpipeline', resource.compartment.id = '<ocid compartimento qa>'}

Allow dynamic-group dg-pipeline-qa to read secret-bundles in compartment qa
      where target.secret.name in ('sut-secreto-jwt', 'sut-clave-semilla')
Allow dynamic-group dg-pipeline-qa to manage repos in compartment qa                  # OCIR
Allow dynamic-group dg-pipeline-qa to manage objects in compartment qa
      where target.bucket.name = 'reportes-qa'
```

- Los secretos de QA y de producción están en **Vaults distintos**, en compartimentos distintos. El pipeline de QA no puede leer los de producción.
- Los secretos se **rotan** desde Vault sin tocar el código. El JWT del SUT expira a los 30 minutos.

## 2. Red y seguridad

- Una **VCN de QA** con **subredes privadas** para los runners y para el ambiente de QA. Nada tiene IP pública.
- **Service Gateway** para llegar a Object Storage, OCIR y Vault sin pasar por internet. **NAT Gateway** solo para salidas necesarias (descargar dependencias), idealmente a través de un mirror interno de PyPI.
- **Network Security Groups**: el runner solo puede hablar con el puerto 8000 del SUT y con los servicios de OCI; el SUT no acepta tráfico de ningún otro lado.
- Las personas entran con **OCI Bastion** (sesiones temporales), nunca con SSH abierto.
- **TLS sin `verify=False`.** Si QA usa certificados de una autoridad interna, su certificado raíz se agrega a la imagen de pruebas (`REQUESTS_CA_BUNDLE`, `SSL_CERT_FILE`). Un certificado vencido o mal configurado debe hacer fallar el pipeline: es justo el tipo de problema que queremos detectar antes de producción.

## 3. Artefactos y observabilidad

- Cada ejecución sube sus reportes a **Object Storage** con [`oci/publicar_reportes.sh`](oci/publicar_reportes.sh), en `reportes/<fecha>/<id de ejecución>/`: JUnit XML, HTML de pytest, trazas y capturas de Playwright, CSV/HTML de Locust y el JSON del SLO.
- **Los reportes se publican también cuando una etapa falla** (bloques `onFailure`). La evidencia más importante es justamente la de una ejecución fallida.
- **Política de ciclo de vida** del bucket:

```json
{"items": [
  {"name": "archivar-a-los-7-dias", "action": "ARCHIVE", "timeAmount": 7,  "timeUnit": "DAYS",
   "isEnabled": true, "objectNameFilter": {"inclusionPrefixes": ["reportes/"]}},
  {"name": "borrar-a-los-90-dias",  "action": "DELETE",  "timeAmount": 90, "timeUnit": "DAYS",
   "isEnabled": true, "objectNameFilter": {"inclusionPrefixes": ["reportes/"]}}
]}
```

- Las trazas de Playwright pueden contener datos de prueba, así que el bucket es **privado**. Para compartir un reporte se usa una **Pre-Authenticated Request** con vencimiento corto.
- Las métricas de Locust (p95, tasa de error) se pueden enviar a **OCI Monitoring** para ver la tendencia entre ejecuciones y alertar si empeoran, aunque sigan dentro del SLO.

## 4. Estrategia contra pruebas inestables y crecimiento

Lo que ya hace la suite y es la base para crecer:
- **Datos aislados por prueba**: cada prueba crea su usuario y sus cuentas. No hay orden ni estado compartido, así que se puede repartir entre procesos y máquinas sin cambios.
- **Esperas por estado, nunca por tiempo fijo** (`expect`, `wait_for_url`). Los fallos de red se simulan con `page.route` y el reloj con `page.clock`, no con esperas reales.
- **Evidencia solo cuando falla**: traza y captura para diagnosticar sin volver a ejecutar.

Cuando la suite crezca a cientos de pruebas:
- **Paralelizar en dos niveles**: `pytest -n auto` dentro de cada máquina, y varias máquinas de un **Instance Pool** de OCI Compute, cada una con una parte de la suite (`pytest-split` según la duración histórica de cada prueba). Los reportes JUnit se unen al final.
- **Un SUT efímero por máquina**: cada runner levanta su propio SUT con Docker Compose, así las máquinas no compiten por la misma base de datos.
- **No reintentar en silencio.** Un reintento automático esconde problemas reales. Si una prueba es inestable, se marca, se registra y se crea una tarea para arreglarla; mientras tanto corre en un trabajo aparte que no bloquea, con fecha límite para volver a la suite principal.
- **Medir la inestabilidad**: guardar el historial de resultados (JUnit en Object Storage) y calcular la tasa de fallo de cada prueba. Una prueba que falla a veces sin cambios de código es inestable, aunque "casi siempre pase".
- **Separar por velocidad**: en cada pull request corren las pruebas marcadas `humo`; la suite completa y la carga, en la rama principal y cada noche.
