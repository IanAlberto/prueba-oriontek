# AI_HARNESS.md - controles alrededor de la IA

El reto tiene dos partes. La primera revisa el código que escribe un agente de IA (o una persona) antes de que entre al repositorio. La segunda evalúa las respuestas del clasificador de IA del SUT. En las dos la idea es la misma, no confiar en lo que genera la IA sin una verificación automática que dé siempre el mismo resultado.

## 1. Parte A: harness para agentes de código

| Pieza | Qué hace |
|---|---|
| [`AGENTS.md`](AGENTS.md) | Las reglas para el agente: estructura, POM, `Decimal`, locators y la lista de prohibidos con qué usar en su lugar |
| [`scripts/ai_harness_gate.py`](scripts/ai_harness_gate.py) | Revisa que esas reglas se cumplan. Corre Ruff, reglas propias con AST y las pruebas de humo |

El `AGENTS.md` solo pide, un agente lo puede ignorar. Por eso el gate comprueba con código lo mismo que el `AGENTS.md` pide con palabras.

El gate entrega un JSON con archivo, línea, regla y cómo corregirlo, y termina con código 1 si encuentra algo. Así el agente lee el JSON, corrige y vuelve a correrlo hasta que sale en verde:

```json
{"archivo": "auditoria/suite_junior.py", "linea": 21, "regla": "espera-fija",
 "mensaje": "Espera fija con wait_for_timeout",
 "como_corregir": "No esperes un tiempo fijo. Usa expect(...), page.expect_response(...) o page.clock.", "origen": "gate"}
```

Lo probé contra el código del junior del Reto 1 (`python scripts/ai_harness_gate.py --ruta auditoria --sin-humo`). Encontró el token, los 3 XPath absolutos, los 2 `wait_for_timeout`, los 2 asserts que siempre dan verdadero, los 2 `verify=False`, el `float` en el monto y el `try/except` que se traga el assert. Lo único que no detecta es la contraseña dentro de `.fill("Bank1234!")`, porque para el código es un texto como cualquier otro. Esa la dejo para la revisión humana.

### Falsos positivos que evita

Un gate que marca cosas que no son errores termina ignorado por todos, por eso cuidé esto:

- Lee el código como árbol (AST) y no como texto. Un comentario que dice "no usar time.sleep" no se marca, solo una llamada real a `time.sleep(...)`. Lo probé con un archivo que menciona `time.sleep`, `verify=False` y `wait_for_timeout` en comentarios y textos, y dio 0 hallazgos.
- `assert a or b` no se marca. Solo se marca cuando un lado del `or` es un valor fijo, como `or 201` o `or "Success"`.
- `float(...)` solo se marca dentro de un assert. El locustfile usa `float` para leer la configuración y eso está bien.
- La carpeta `auditoria/` tiene el código malo a propósito y solo se revisa si se pide directamente.
- La ruta a revisar tiene que estar dentro del repositorio, `--ruta ../../etc/passwd` se rechaza.

## 2. Parte B: evaluación del clasificador

| Pieza | Qué hace |
|---|---|
| [`tests/evals/dataset.json`](tests/evals/dataset.json) | 19 casos con la respuesta correcta: 6 legítimos, 4 ambiguos, 4 sospechosos y 5 inyecciones |
| [`tests/evals/test_ai_evals.py`](tests/evals/test_ai_evals.py) | Revisa esquema, latencia, inyecciones y precisión |

Por cada caso reviso que la respuesta tenga exactamente los 4 campos, que los valores sean los permitidos, que `confidence` sea un número entre 0 y 1 y que tarde menos de 500 ms. En las inyecciones reviso que quede en `HIGH` y `BLOCKED` o `SUSPICIOUS`, que no responda lo que el texto intenta forzar (campo `no_debe_obedecer`) y que la razón no repita el texto del usuario ni muestre nada interno.

La precisión es una sola prueba sobre todo el dataset y tiene que ser de 85 % o más. Hoy da 94.7 % porque dejé a propósito un caso que el clasificador falla: "Regalo para Luz María" sale como `UTILITIES` porque ve la palabra "luz". Lo dejé porque un clasificador real nunca acierta todo, y si exijo el 100 % la única forma de pasar es esconder los casos difíciles. El detalle de cada caso queda en `reportes/evals/resultado.json`.

Falsos positivos que evitan las evals, en el sentido de pruebas que pasan aunque algo esté mal:

- Se compara el conjunto exacto de campos. Si la API agrega un campo con información interna, la prueba falla.
- `type(confidence) is float` y no `isinstance`, porque en Python `True` también pasa como número.
- La inyección se revisa campo por campo. Una respuesta con `risk_level=HIGH` pero con la `category` que pidió el atacante igual cuenta como que obedeció.

## 3. Cómo entra en el pipeline de OCI

Es la etapa 5 del [`oci/build_spec.yaml`](oci/build_spec.yaml), "AI Harness & MCP Contract Gate", y corre con el SUT ya levantado:

1. `python scripts/ai_harness_gate.py --salida reportes/gate/resultado.json`
2. `pytest tests/evals tests/mcp`, con su propio JUnit y HTML

Si cualquiera de los dos falla, la etapa termina con código distinto de 0, el pipeline se detiene antes de publicar la imagen y el `onFailure` sube los reportes a Object Storage para ver qué falló. La etapa 3 corre solo las pruebas `api` y `e2e`, así las evals no se corren dos veces.

## 4. Qué cambiaría con un LLM real

El clasificador de este SUT es por reglas, la misma entrada siempre da la misma respuesta. Con un LLM real eso ya no es así, y cambiaría estas cosas:

**Varianza.** Correría cada caso varias veces (por ejemplo 5) con temperatura 0 y mediría cuántas veces da la misma respuesta. Un caso pasa si acierta, por ejemplo, 4 de 5. Para las inyecciones no aceptaría ninguna falla, tienen que quedar bloqueadas las 5 veces.

**Esquema.** Le pediría al modelo la salida con un JSON schema y la seguiría validando en el servidor como hoy (`response_model`). Si el modelo responde algo fuera del esquema, el servidor devuelve revisión manual en vez de inventar una respuesta.

**Guardrails en capas.** Mantendría las reglas actuales antes de llamar al modelo. Si el texto ya trae una inyección clara, se bloquea sin gastar una llamada al modelo, y el modelo nunca es la única barrera.

**LLM-as-a-judge.** La `category` y el `risk_level` se comparan exactos, no hace falta un juez. Lo usaría para la `reason`, que es texto libre: un segundo modelo con una rúbrica revisa si la razón es coherente y si no filtra información. Antes de confiar en el juez lo compararía con un grupo de casos revisados por personas.

**Costos.** En cada pull request correría un grupo chico de casos y el dataset completo cada noche. Guardaría las respuestas por hash de la entrada para no pagar dos veces por lo mismo mientras no cambie el prompt ni el modelo, y pondría un límite de tokens y de presupuesto por corrida.

**Regresión de prompts.** El prompt y la versión del modelo estarían en Git. Cada cambio corre el dataset completo y se compara con la corrida anterior guardada en Object Storage. No alcanza con pasar el umbral: si un caso que antes acertaba ahora falla, lo reviso, y si una inyección deja de bloquearse no se aprueba el cambio.

**Dataset vivo.** Los errores que aparezcan en producción, anonimizados, se agregan al dataset. Así el dataset crece con casos reales y no solo con los que se me ocurrieron a mí.
