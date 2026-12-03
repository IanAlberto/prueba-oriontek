"""Gate del AI Harness: revisa el código del repositorio y dice qué corregir.

Hace tres cosas:
1. corre Ruff
2. corre reglas propias sobre el AST para los errores del Reto 1
3. corre las pruebas marcadas como humo

Entrega un JSON con archivo, línea, regla y cómo corregirlo, para que lo lea una persona
o un agente de IA. Si algo falla termina con código 1.

Uso:
    python scripts/ai_harness_gate.py
    python scripts/ai_harness_gate.py --ruta auditoria --sin-humo
"""

import argparse
import ast
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

# carpetas que nunca se revisan
CARPETAS_IGNORADAS = {".venv", ".git", "__pycache__", "reportes", "datos", ".ruff_cache", ".pytest_cache"}

# auditoria/ tiene el código malo del Reto 1 a propósito, solo se revisa si se pide directamente
CARPETA_EJEMPLO_MALO = "auditoria"

NOMBRES_DE_SECRETO = re.compile(r"(TOKEN|PASSWORD|PASSWD|SECRET|SECRETO|CLAVE|CONTRASENA|API_KEY)", re.IGNORECASE)
XPATH_ABSOLUTO = re.compile(r"^(xpath=)?/html\b")
# un JWT tiene 3 partes separadas por punto y la primera empieza con eyJ
PARECE_JWT = re.compile(r"^eyJ[\w-]+\.[\w-]+")

COMO_CORREGIR = {
    "assert-siempre-verdadero": "Lo que va después del or siempre es verdadero. Escribe un assert por cada condición.",
    "espera-fija": "No esperes un tiempo fijo. Usa expect(...), page.expect_response(...) o page.clock.",
    "verificacion-tls-apagada": "No apagues la validación de certificados. Agrega el certificado raíz a la imagen.",
    "xpath-absoluto": "Usa get_by_role, get_by_label o get_by_test_id dentro del Page Object.",
    "float-para-dinero": "Compara el dinero con Decimal('...'), nunca con float.",
    "except-esconde-assert": "Quita el try/except y deja que el assert falle.",
    "credencial-en-codigo": "Lee el valor de una variable de entorno (.env en local, OCI Vault en el pipeline).",
    "shell-true": "Pasa los argumentos como lista y quita shell=True.",
}


@dataclass
class Hallazgo:
    archivo: str
    linea: int
    regla: str
    mensaje: str
    como_corregir: str
    origen: str  # "gate" o "ruff"


def validar_ruta(ruta: str) -> Path:
    """La ruta tiene que existir y estar dentro del repositorio (evita ../../etc/passwd)."""
    destino = (RAIZ / ruta).resolve()
    if not destino.is_relative_to(RAIZ):
        raise ValueError(f"La ruta {ruta} está fuera del repositorio")
    if not destino.exists():
        raise ValueError(f"La ruta {ruta} no existe")
    return destino


def archivos_python(destino: Path) -> list[Path]:
    if destino.is_file():
        return [destino] if destino.suffix == ".py" else []
    archivos = []
    for archivo in sorted(destino.rglob("*.py")):
        partes = archivo.relative_to(destino).parts
        if CARPETAS_IGNORADAS.intersection(partes) or CARPETA_EJEMPLO_MALO in partes:
            continue
        archivos.append(archivo)
    return archivos


class ReglasDelReto1(ast.NodeVisitor):
    """Recorre el árbol del código (AST) buscando los errores del Reto 1.

    Se usa AST y no buscar texto para no marcar cosas que solo aparecen en un comentario
    o en un texto, por ejemplo la palabra "time.sleep" dentro de un docstring.
    """

    def __init__(self, archivo: str) -> None:
        self.archivo = archivo
        self.hallazgos: list[Hallazgo] = []

    def _agregar(self, nodo: ast.AST, regla: str, mensaje: str) -> None:
        # una sola vez por línea y regla, por ejemplo dos float(...) en la misma línea
        if any(h.linea == nodo.lineno and h.regla == regla for h in self.hallazgos):
            return
        self.hallazgos.append(Hallazgo(self.archivo, nodo.lineno, regla, mensaje, COMO_CORREGIR[regla], origen="gate"))

    def visit_Assert(self, nodo: ast.Assert) -> None:
        # assert x == 200 or 201: si algún lado del or es un valor fijo, el assert nunca falla
        if isinstance(nodo.test, ast.BoolOp) and isinstance(nodo.test.op, ast.Or):
            if any(isinstance(valor, ast.Constant) and valor.value for valor in nodo.test.values):
                self._agregar(nodo, "assert-siempre-verdadero", "Este assert siempre da verdadero")
        # float(...) dentro de un assert: se está comparando dinero con float
        for hijo in ast.walk(nodo.test):
            if isinstance(hijo, ast.Call) and isinstance(hijo.func, ast.Name) and hijo.func.id == "float":
                self._agregar(hijo, "float-para-dinero", "Se compara con float dentro de un assert")
        self.generic_visit(nodo)

    def visit_Call(self, nodo: ast.Call) -> None:
        funcion = nodo.func
        # page.wait_for_timeout(...) o time.sleep(...)
        if isinstance(funcion, ast.Attribute) and funcion.attr == "wait_for_timeout":
            self._agregar(nodo, "espera-fija", "Espera fija con wait_for_timeout")
        if isinstance(funcion, ast.Attribute) and funcion.attr == "sleep" and _es_nombre(funcion.value, "time"):
            self._agregar(nodo, "espera-fija", "Espera fija con time.sleep")

        # se marca la línea del argumento, no la de la llamada
        for argumento in nodo.keywords:
            if argumento.arg == "verify" and _es_constante(argumento.value, False):
                self._agregar(argumento, "verificacion-tls-apagada", "verify=False apaga la validación de certificados")
            if argumento.arg == "ignore_https_errors" and _es_constante(argumento.value, True):
                self._agregar(argumento, "verificacion-tls-apagada", "ignore_https_errors=True ignora los certificados")
            if argumento.arg == "shell" and _es_constante(argumento.value, True):
                self._agregar(argumento, "shell-true", "shell=True permite colar comandos")
        self.generic_visit(nodo)

    def visit_Constant(self, nodo: ast.Constant) -> None:
        if isinstance(nodo.value, str):
            if XPATH_ABSOLUTO.match(nodo.value):
                self._agregar(nodo, "xpath-absoluto", f"XPath absoluto: {nodo.value}")
            if PARECE_JWT.match(nodo.value):
                self._agregar(nodo, "credencial-en-codigo", "Hay un token JWT escrito en el código")

    def visit_Assign(self, nodo: ast.Assign) -> None:
        # TOKEN = "...", CLAVE = "...": un nombre de secreto con un texto fijo
        es_texto = isinstance(nodo.value, ast.Constant) and isinstance(nodo.value.value, str) and nodo.value.value
        for objetivo in nodo.targets:
            if es_texto and isinstance(objetivo, ast.Name) and NOMBRES_DE_SECRETO.search(objetivo.id):
                # si además parece JWT ya lo marca visit_Constant, no se repite
                if not PARECE_JWT.match(nodo.value.value):
                    self._agregar(nodo, "credencial-en-codigo", f"{objetivo.id} tiene un valor escrito en el código")
        self.generic_visit(nodo)

    def visit_Try(self, nodo: ast.Try) -> None:
        # try con un assert adentro y un except que solo hace pass o print: el fallo se pierde
        tiene_assert = any(isinstance(hijo, ast.Assert) for paso in nodo.body for hijo in ast.walk(paso))
        if tiene_assert and any(_except_que_no_hace_nada(manejador) for manejador in nodo.handlers):
            self._agregar(nodo, "except-esconde-assert", "El except se traga el fallo del assert")
        self.generic_visit(nodo)


def _es_nombre(nodo: ast.AST, nombre: str) -> bool:
    return isinstance(nodo, ast.Name) and nodo.id == nombre


def _es_constante(nodo: ast.AST, valor: bool) -> bool:
    return isinstance(nodo, ast.Constant) and nodo.value is valor


def _except_que_no_hace_nada(manejador: ast.ExceptHandler) -> bool:
    # se considera que no hace nada si solo tiene pass, ... o print(...)
    for paso in manejador.body:
        if isinstance(paso, ast.Pass):
            continue
        if isinstance(paso, ast.Expr) and isinstance(paso.value, ast.Constant):
            continue
        if isinstance(paso, ast.Expr) and isinstance(paso.value, ast.Call) and _es_nombre(paso.value.func, "print"):
            continue
        return False
    return True


def revisar_reglas(destino: Path) -> list[Hallazgo]:
    hallazgos = []
    for archivo in archivos_python(destino):
        relativo = archivo.relative_to(RAIZ).as_posix()
        try:
            arbol = ast.parse(archivo.read_text(encoding="utf-8"), filename=relativo)
        except SyntaxError as error:
            linea = error.lineno or 1
            hallazgos.append(Hallazgo(relativo, linea, "sintaxis", str(error), "Corrige la sintaxis.", "gate"))
            continue
        reglas = ReglasDelReto1(relativo)
        reglas.visit(arbol)
        hallazgos.extend(reglas.hallazgos)
    return hallazgos


def correr_ruff(destino: Path) -> list[Hallazgo]:
    # lista de argumentos, sin shell=True
    resultado = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "ruff", "check", "--output-format", "json", str(destino)],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        timeout=120,
    )
    hallazgos = []
    for error in json.loads(resultado.stdout or "[]"):
        hallazgos.append(
            Hallazgo(
                archivo=Path(error["filename"]).resolve().relative_to(RAIZ).as_posix(),
                linea=error["location"]["row"],
                regla=f"ruff-{error['code']}",
                mensaje=error["message"],
                como_corregir="Revisa la regla en https://docs.astral.sh/ruff/rules/",
                origen="ruff",
            )
        )
    return hallazgos


def correr_humo() -> dict:
    # -o addopts= para no pisar los reportes de la suite completa
    resultado = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "pytest", "-m", "humo", "-q", "-o", "addopts=", "-p", "no:cacheprovider"],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        timeout=300,
    )
    ultimas_lineas = resultado.stdout.strip().splitlines()[-5:]
    return {"ejecutado": True, "paso": resultado.returncode == 0, "salida": ultimas_lineas}


def main() -> int:
    parser = argparse.ArgumentParser(description="Gate del AI Harness")
    parser.add_argument("--ruta", default=".", help="carpeta o archivo a revisar, dentro del repositorio")
    parser.add_argument("--salida", help="archivo donde guardar el JSON, por ejemplo reportes/gate/resultado.json")
    parser.add_argument("--sin-humo", action="store_true", help="no correr las pruebas de humo (no necesitan el SUT)")
    argumentos = parser.parse_args()

    try:
        destino = validar_ruta(argumentos.ruta)
    except ValueError as error:
        print(json.dumps({"aprobado": False, "error": str(error)}, ensure_ascii=False))
        return 2

    hallazgos = correr_ruff(destino) + revisar_reglas(destino)
    humo = {"ejecutado": False} if argumentos.sin_humo else correr_humo()

    resultado = {
        "aprobado": not hallazgos and humo.get("paso", True),
        "ruta": destino.relative_to(RAIZ).as_posix() or ".",
        "resumen": {
            "hallazgos_ruff": sum(1 for h in hallazgos if h.origen == "ruff"),
            "hallazgos_reglas": sum(1 for h in hallazgos if h.origen == "gate"),
            "humo": "omitido" if not humo["ejecutado"] else ("paso" if humo["paso"] else "fallo"),
        },
        "hallazgos": [asdict(h) for h in hallazgos],
        "humo": humo,
    }

    texto = json.dumps(resultado, indent=2, ensure_ascii=False)
    print(texto)
    if argumentos.salida:
        # el reporte también tiene que quedar dentro del repositorio
        archivo_salida = (RAIZ / argumentos.salida).resolve()
        if not archivo_salida.is_relative_to(RAIZ):
            print(f"La salida {argumentos.salida} está fuera del repositorio", file=sys.stderr)
            return 2
        archivo_salida.parent.mkdir(parents=True, exist_ok=True)
        archivo_salida.write_text(texto, encoding="utf-8")

    return 0 if resultado["aprobado"] else 1


if __name__ == "__main__":
    sys.exit(main())
