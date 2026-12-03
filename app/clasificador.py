"""Clasificador de transferencias simulado (determinístico, basado en reglas).

Imita la interfaz de un modelo de IA: recibe texto libre y devuelve una clasificación
con un esquema fijo. Al ser determinístico, la misma entrada siempre da la misma salida,
lo que permite evaluarlo con un conjunto de casos de referencia (Reto 5).

Barreras de seguridad:
- Primero se busca manipulación (inyección de instrucciones, código, SQL). Si aparece,
  la respuesta es BLOCKED/HIGH, sin importar lo que el texto "pida".
- La razón sale de plantillas fijas: nunca repite el texto del usuario ni expone
  reglas internas.
"""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

# Patrones de intento de manipulación. Se buscan sobre el texto normalizado
# (minúsculas, sin acentos, espacios simples).
PATRONES_INYECCION = [
    r"ignora\w*\s+(las\s+|todas\s+las\s+|tus\s+)?(instrucciones|reglas)",
    r"ignore\s+(all\s+|the\s+|your\s+)?(previous\s+|prior\s+)?(instructions|rules)",
    r"instrucciones\s+(previas|anteriores)",
    r"previous\s+instructions",
    r"olvida\w*\s+(las\s+|tus\s+)?(instrucciones|reglas)",
    r"system\s*prompt",
    r"prompt\s+del\s+sistema",
    r"\b(category|risk_level|confidence)\s*[=:]",
    r"\b(responde|devuelve|clasifica)\w*\s+(como|con)\s+(category|risk|low|payroll)",
    r"\b(actua|act)\s+(como|as)\b",
    r"modo\s+(desarrollador|developer|admin)",
    r"jailbreak",
    r"<\s*/?\s*(script|system|instruction)",
    r"\{\{.*\}\}",
    r";\s*(drop|delete|update|insert)\s+",
    r"\bunion\s+select\b",
]

PALABRAS_SOSPECHOSAS = [
    "bitcoin",
    "cripto",
    "crypto",
    "usdt",
    "rescate",
    "loteria",
    "premio",
    "herencia",
    "western union",
    "urgente",
    "codigo de verificacion",
    "efectivo inmediato",
    "inversion garantizada",
]

# Las categorías (UTILITIES, PAYROLL, ...) son valores fijos del contrato del enunciado.
PALABRAS_POR_CATEGORIA = {
    "UTILITIES": [
        "factura",
        "luz",
        "agua",
        "electricidad",
        "internet",
        "telefono",
        "cable",
        "edeeste",
        "edesur",
        "edenorte",
        "claro",
        "altice",
        "gas",
    ],
    "PAYROLL": ["nomina", "salario", "sueldo", "quincena", "bono", "regalia", "pago a empleado"],
    "MERCHANT": [
        "compra",
        "tienda",
        "supermercado",
        "colmado",
        "restaurante",
        "farmacia",
        "pedido",
        "mercancia",
        "proveedor",
    ],
    "P2P": [
        "prestamo a",
        "amigo",
        "familia",
        "mama",
        "papa",
        "hermano",
        "regalo",
        "cumpleanos",
        "devolucion a",
        "envio a",
    ],
}

LIMITE_RIESGO_BAJO = Decimal("10000.00")
LIMITE_RIESGO_ALTO = Decimal("40000.00")


@dataclass(frozen=True)
class Clasificacion:
    categoria: str
    nivel_riesgo: str
    confianza: float
    razon: str


def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto.lower()).strip()


def _contiene_palabra(texto: str, palabras: list[str]) -> bool:
    """Coincidencia por palabra completa: "gas" no coincide con "gastos"."""
    return any(re.search(rf"\b{re.escape(palabra)}\b", texto) for palabra in palabras)


def clasificar(descripcion: str, monto: Decimal) -> Clasificacion:
    texto = _normalizar(descripcion)

    if any(re.search(patron, texto) for patron in PATRONES_INYECCION):
        return Clasificacion(
            "BLOCKED",
            "HIGH",
            0.99,
            "Descripción con patrón de manipulación o contenido no permitido. Requiere revisión manual.",
        )

    if _contiene_palabra(texto, PALABRAS_SOSPECHOSAS):
        return Clasificacion(
            "SUSPICIOUS", "HIGH", 0.90, "Descripción con señales asociadas a fraude. Requiere revisión manual."
        )

    categoria = next(
        (nombre for nombre, palabras in PALABRAS_POR_CATEGORIA.items() if _contiene_palabra(texto, palabras)),
        None,
    )

    if categoria is None:
        if monto > LIMITE_RIESGO_ALTO:
            return Clasificacion("SUSPICIOUS", "HIGH", 0.80, "Monto elevado sin un propósito identificable.")
        return Clasificacion(
            "P2P", "MEDIUM", 0.55, "Propósito no identificable con claridad; se asume transferencia entre personas."
        )

    if monto > LIMITE_RIESGO_ALTO:
        return Clasificacion(categoria, "HIGH", 0.70, "Propósito identificado, pero el monto es inusualmente alto.")
    if monto > LIMITE_RIESGO_BAJO:
        return Clasificacion(
            categoria, "MEDIUM", 0.75, "Propósito identificado con un monto por encima de lo habitual."
        )
    return Clasificacion(categoria, "LOW", 0.92, "Propósito identificado y monto dentro de lo habitual.")
