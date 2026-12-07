"""Spec de src/metrics.py: cuánto cuesta una llamada al LLM.

No llama a ninguna API: son cuentas con números conocidos. Los resultados esperados se
calcularon a mano con la página oficial de precios, sin leer PRICES: si alguien cambia un
precio por error, la spec lo nota.

Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_metrics
"""
import logging
import sys
from pathlib import Path

try:
    from src.metrics import PRICES, cost_usd
except ImportError as error:
    sys.exit(f"Todavía no existe lo que esta spec importa de src/metrics.py:\n  {error}")

resultados = []  # lista de (nombre_del_caso, paso_bien: bool)


def check(nombre, ok):
    resultados.append((nombre, bool(ok)))


class Juntar(logging.Handler):
    """Guarda (logger, nivel, mensaje) de lo que llega al logger raíz desde WARNING, en vez de imprimirlo."""

    def __init__(self):
        super().__init__(level=logging.WARNING)
        self.mensajes = []

    def emit(self, record):
        self.mensajes.append((record.name, record.levelno, record.getMessage()))


# Sin basicConfig, el logger raíz no tiene handlers: con el nuestro, los avisos quedan acá y
# no ensucian el reporte.
avisos = Juntar()
logging.getLogger().addHandler(avisos)

# ---------- El costo de una llamada (M1L1, Fórmula de costo) ----------
# costo = entrada × precio_entrada / 1M + salida × precio_salida / 1M: cada parte con su precio.
check("haiku: 1 millón de tokens de entrada -> USD 0,10", cost_usd("claude-haiku-5-5", 1_000_000, 0) == 0.10)
check("haiku: 1 millón de tokens de salida -> USD 0,50", cost_usd("claude-haiku-5-5", 0, 1_000_000) == 0.50)
# El t1 de la fase 1 (PLAN.md): 508 de entrada y 344 de salida, que allá figura redondeado a 0,000223.
check("haiku: 508 y 344 tokens -> USD 0,0002228 (el t1 medido en la fase 1)",
      cost_usd("claude-haiku-5-5", 508, 344) == 0.0002228)
# Sin el round de cost_usd, esta cuenta da 0.00024399999999999997: el ruido de los float.
check("haiku: 940 y 300 tokens -> USD 0,000244 justo, sin ruido de float",
      cost_usd("claude-haiku-5-5", 940, 300) == 0.000244)
# Tokens distintos a propósito: con 1.000 y 1.000, los precios al revés darían lo mismo.
check("sonnet 5.5: 1.000 y 100 tokens -> USD 0,003", cost_usd("claude-sonnet-5-5", 1000, 100) == 0.003)
check("opus 5.5: 1.000 y 100 tokens -> USD 0,006", cost_usd("claude-opus-5-5", 1000, 100) == 0.006)
check("nvidia: 0.0 explícito (tier gratuito), no None",
      cost_usd("nvidia/nemotron-3.5-super-vl-120b-a12b", 336, 114) == 0.0)

# ---------- Cuando no se puede saber: None, nunca 0 (M1L1) ----------
# Un 0 se sumaría como "gratis" y nadie se enteraría: es la trampa del usage vacío en streaming.
check("sin tokens (la llamada falló) -> None, no 0", cost_usd("claude-haiku-5-5", None, None) is None)
check("solo sin tokens de salida -> None, no 0", cost_usd("claude-haiku-5-5", 940, None) is None)
check("modelo sin precio en la tabla -> None, no 0", cost_usd("claude-modelo-nuevo", 940, 300) is None)
check("modelo sin precio -> un WARNING que lo nombra",
      any(n == "src.metrics" and lv == logging.WARNING and "claude-modelo-nuevo" in m for n, lv, m in avisos.mensajes))

# La configuración de ejemplo tiene que poder costearse: si alguien cambia un modelo en
# .env.example y no lo suma a la tabla, sus llamadas quedarían con costo null.
EJEMPLO = Path(__file__).resolve().parent.parent / ".env.example"
modelos = [linea.split("=", 1)[1].strip() for linea in EJEMPLO.read_text(encoding="utf-8").splitlines()
           if linea.startswith(("ANTHROPIC_MODEL=", "NVIDIA_MODEL="))]
check("los dos modelos de .env.example tienen precio en PRICES", len(modelos) == 2 and all(m in PRICES for m in modelos))


# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
