# AUDIT.md - Revisión de la suite de transferencias

**Decisión: no aprobar el Pull Request.**

Las pruebas pasan en verde aunque el sistema tenga errores, y el código contiene credenciales. Más abajo detallo los problemas en orden de riesgo, por qué la suite da falsos positivos y cómo los corregí en mi propia suite.

El código revisado está copiado en [`auditoria/suite_junior.py`](auditoria/suite_junior.py). Los números de línea se refieren a ese archivo.

---

## 1. Cómo ordené los hallazgos

Hice el analisis basado en esta pregunta: **¿este problema puede hacer que un error llegue a producción sin que nadie se entere?**


Principalmente el punto 1, 2 son los causantes del falso positivo aunque el sistema este roto. Esto quita la calidad a las pruebas y veracidad en sus resultados. El proyecto de este punto tiene un pilar importante que es seguridad y veracidad, por lo que entiendo las pruebas tambien deben cumplir con dichos pilares.


| # | Hallazgo | Líneas | Criticidad | Prioridad |
|---|---|---|---|---|
| 1 | Asserts que siempre dan verdadero | 29, 40 | crítica | alta |
| 2 | Credenciales en el código y verificación HTTPS desactivada | 9, 19, 38, 56 | crítica | alta |
| 3 | `try/except` que esconde el fallo de un assert | 58–61 | crítica | alta |
| 4 | La prueba 2 valida el primer registro, no la transferencia que se creó | 42 | alta | alta |
| 5 | Se usa `float` para validar montos de dinero | 44 | alta | alta |

---

## 2. Hallazgos

### 1. Asserts que siempre dan verdadero 

```python
assert "Transfer" in toast or "Success"
assert resp.status_code == 200 or 201
```

En ambos casos python evalua que del lado del or y al no ser texto vacio lo toma como verdadero. De igual forma con la validacion del codigo de estatus siempre lo toma verdadero incluso aunque el estatus code de diferente. Esto crea el falso positivo. El in tambien afecta el resultado porque si el mensaje tiene la palabra transfer aunque sea de error la tomara como verdadera y pasara la prueba

**Corrección:** para solucionarlo no utilizar el or en los asserts y comparar el texto completo, no solo una parte con in

```python
assert resp.status_code == 200
assert toast == "Transfer"
```

### 2. Credenciales en el código y HTTPS sin verificar 

```python
TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.qa_admin_static_token"
.fill("Bank1234!")
verify=False
```

Se esta exponiendo informacion importante en la prueba. Dicha informacion es de administrador. Esto deberia ser una variable del env y ser llamada en el CI/CD. Tampoco podriamos detectar la certificacion HTTPS, si vence o no


**Corrección:**
En este caso no desactivamos la verificacion https pero ademas leemos las credenciales desde las variables de entorno

```python
TOKEN = os.environ["TOKEN_QA"]
CLAVE = os.environ["CLAVE_QA"]
page.get_by_label("Contraseña").fill(CLAVE)
resp = requests.get(url, headers=headers, timeout=10)  # sin verify=False, se valida el certificado
```



### 3. `try/except` que esconde el fallo

```python
try:
    assert resp.status_code == 204
except Exception as e:
    print(f"Warning during cleanup: {e}")
```

En este caso, como tiene un try/catch si el assert falla mostrara el mensaje pero la prueba dara exitosa


**Corrección:** 
```python
assert resp.status_code == 204
```


### 4. La prueba 2 valida el primer registro

```python
latest = resp.json()["data"][0]
```

La prueba 2 esta validando la transferencia mas reciente de la cuenta, no la que se hizo en la prueba 1. Si esa data fue realizada por otro qa o en otro dia, se toma esa y podria no mostrar el fallo actual del sistema


**Corrección:** 
Se utiliza el transfer_id que devuelve la creacion de la transferencia y se busca ese registro. Usando una lista filtrada

```python
registro = [t for t in resp.json()["data"] if t["id"] == transfer_id]
```


### 5. Se usa `float` para el dinero

```python
assert float(latest["amount"]) + float(fee_from(latest)) == 100.25
```

`float` no es preciso con decimales. Esto afectaria las pruebas basados en los montos a utilizar y si se cambian en algun momento la prueba puede fallar aunque el sistema este funcionando de forma correcta

**Corrección:**

Mi recomendacion es utilizar  `Decimal` para todos los montos y calculos. De esta forma el redondeo se hace mas efectivo

## 3. Cómo lo apliqué en mi solución

- **Mi suite de pruebas (Reto 2)** evita todos estos problemas: comparaciones exactas, `Decimal` para el dinero, validación en la base de datos, datos propios para cada prueba, credenciales en `.env` y ejecución en paralelo.
- **`AGENTS.md` (Reto 5)** prohíbe estas prácticas a cualquier IA que escriba código en el repositorio.
- **`scripts/ai_harness_gate.py` (Reto 5)** las detecta de forma automática. Para comprobar que funciona, lo ejecuto contra `auditoria/suite_junior.py` y encuentra los hallazgos 1, 3 y 5, y del 2 todo menos la contraseña de la línea 19, indicando archivo y línea. También encuentra los XPath absolutos y los `wait_for_timeout`. El hallazgo 4 y la contraseña dentro de `.fill` dependen de entender qué hace la prueba, por eso los dejo para la revisión humana.
