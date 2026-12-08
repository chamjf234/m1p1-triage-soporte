"""Spec de src/metrics.py: cuánto cuesta una llamada al LLM y cómo queda su línea en metrics.jsonl.

No llama a ninguna API: son cuentas con números conocidos y un archivo temporal (nunca el
data/metrics.jsonl de verdad). Los costos esperados se calcularon a mano con la página oficial
de precios, sin leer PRICES: si alguien cambia un precio por error, la spec lo nota.

Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_metrics
"""
import json
import logging
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

# METRICS_PATH apunta a un archivo temporal ANTES de importar src.metrics: aunque alguien lea la
# variable al importar el módulo, la spec nunca toca el data/metrics.jsonl de verdad.
TMP = Path(tempfile.mkdtemp(prefix="check_metrics_"))
ARCHIVO = TMP / "metrics.jsonl"
os.environ["METRICS_PATH"] = str(ARCHIVO)

try:
    from src.metrics import FIELDS, PRICES, cost_usd, prompt_hash, recorder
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

# ---------- La huella del prompt (fila 4 del repaso) ----------
PROMPT = {"version": "v1", "notas": "línea base", "system": "Clasifica el ticket.", "user": "<ticket>\n{ticket}\n</ticket>"}
huella = prompt_hash(PROMPT)
check("prompt_hash: 12 caracteres hexadecimales", len(huella) == 12 and all(c in "0123456789abcdef" for c in huella))
# El valor se calculó aparte: sha256 del JSON ["Clasifica el ticket.", "<ticket>\n{ticket}\n</ticket>"].
# Tiene que salir igual en cualquier proceso y máquina: hash() de Python cambia en cada ejecución.
check("prompt_hash: el mismo prompt da siempre el mismo hash (c12f32e39fd3)",
      prompt_hash(dict(PROMPT)) == huella == "c12f32e39fd3")
check("prompt_hash: cambia si cambia el system", prompt_hash({**PROMPT, "system": "Clasificá el ticket."}) != huella)
check("prompt_hash: cambia si cambia la plantilla user", prompt_hash({**PROMPT, "user": "{ticket}"}) != huella)
check("prompt_hash: no cambia con las notas del YAML (el modelo no las lee)", prompt_hash({**PROMPT, "notas": "otra"}) == huella)
# Pegar los dos textos sin separarlos confundiría "ab" + "c" con "a" + "bc".
check("prompt_hash: no confunde dónde termina el system",
      prompt_hash({"system": "ab", "user": "c"}) != prompt_hash({"system": "a", "user": "bc"}))

# ---------- La línea de metrics.jsonl (M1L5, Registro de tokens, latencia y costo) ----------


def lineas():
    """Las líneas del archivo temporal, ya parseadas (ninguna si no existe o si alguna no es JSON)."""
    if not ARCHIVO.exists():
        return []
    try:
        return [json.loads(linea) for linea in ARCHIVO.read_text(encoding="utf-8").splitlines()]
    except json.JSONDecodeError:  # p. ej., sin el "\n" dos JSON quedan pegados: los casos fallan sin cortar la spec
        return []


# Una ejecución con dos llamadas: la primera responde y la segunda falla. Es lo que informa
# triage() en cada caso (tarea 3).
record = recorder("v1", PROMPT)
record({"provider": "anthropic", "model": "claude-haiku-5-5", "attempt": 1, "fallback_from": None,
        "finish": "stop", "prompt_tokens": 940, "completion_tokens": 300, "latency_s": 2.5})
record({"provider": "anthropic", "model": "claude-haiku-5-5", "attempt": 2, "fallback_from": None,
        "error": "ProviderUnavailable", "latency_s": 8.1})
todas = lineas()
primera = todas[0] if todas else {}
segunda = todas[1] if len(todas) > 1 else {}
check("append-only: dos llamadas -> dos líneas en el archivo", len(todas) == 2)
# Escritas a mano, sin leer FIELDS (como los costos, sin leer PRICES): si alguien saca "model" o un
# token de FIELDS, el costo deja de poder rehacerse, y la spec lo nota.
COLUMNAS = ["timestamp", "request_id", "prompt_version", "prompt_hash", "provider", "model", "attempt",
            "fallback_from", "finish", "error", "prompt_tokens", "completion_tokens", "total_tokens",
            "latency_s", "cost_usd", "cached"]
check("FIELDS y cada línea: las 16 columnas, en ese orden",
      list(FIELDS) == COLUMNAS and bool(todas) and all(list(linea) == COLUMNAS for linea in todas))
check("la línea copia lo que informó triage (provider, attempt, finish, latency_s)",
      (primera.get("provider"), primera.get("attempt"), primera.get("finish"), primera.get("latency_s")) == ("anthropic", 1, "stop", 2.5))
check("total_tokens = prompt + completion (940 + 300)", primera.get("total_tokens") == 1240)
check("cost_usd sale de la tabla: 940 y 300 con Haiku -> USD 0,000244", primera.get("cost_usd") == 0.000244)
check("lo que triage no informó queda en null (error, en la que respondió)", "error" in primera and primera["error"] is None)
check("la llamada que falló: su error y su latencia, con tokens y costo en null",
      (segunda.get("error"), segunda.get("latency_s"), segunda.get("prompt_tokens"), segunda.get("total_tokens"), segunda.get("cost_usd"))
      == ("ProviderUnavailable", 8.1, None, None, None))
check("las llamadas de una ejecución comparten request_id",
      bool(primera.get("request_id")) and primera.get("request_id") == segunda.get("request_id"))
check("prompt_version y prompt_hash, los del recorder", (primera.get("prompt_version"), primera.get("prompt_hash")) == ("v1", huella))
# Siempre el mismo formato y largo ("2026-12-07T11:51:37+00:00"): así las líneas se ordenan como texto.
momento = primera.get("timestamp")
try:
    en_utc = datetime.fromisoformat(momento).utcoffset() == timedelta(0) and len(momento) == 25
except (TypeError, ValueError):  # TypeError: no es un texto (el time.time() de M1L5 da un float)
    en_utc = False
check("timestamp en ISO-8601, en UTC y con segundos", en_utc)

# Otra ejecución de la CLI es otro recorder: su request_id no se mezcla con el anterior.
recorder("v1", PROMPT)({"provider": "nvidia", "model": "nvidia/nemotron-3.5-super-vl-120b-a12b", "attempt": 1,
                        "fallback_from": "anthropic", "finish": "stop", "prompt_tokens": 336, "completion_tokens": 114,
                        "latency_s": 1.2})
todas = lineas()
tercera = todas[2] if len(todas) > 2 else {}
check("otra ejecución -> otro request_id, en una línea más",
      len(todas) == 3 and bool(tercera.get("request_id")) and tercera.get("request_id") != primera.get("request_id"))
check("nvidia -> cost_usd 0.0, y fallback_from se guarda", (tercera.get("cost_usd"), tercera.get("fallback_from")) == (0.0, "anthropic"))

# Lo que no está en FIELDS no se escribe: el archivo se sube a un repo público (M1L4, Manejo de PII).
recorder("v1", PROMPT)({"provider": "anthropic", "model": "claude-haiku-5-5", "attempt": 1, "ticket": "me cobraron dos veces, mi DNI es 30123456"})
check("una clave que no está en FIELDS no llega al archivo (ni el texto del ticket)",
      ARCHIVO.exists() and "30123456" not in ARCHIVO.read_text(encoding="utf-8"))

# Si el archivo no se puede escribir, la respuesta ya está pagada: avisa y sigue.
os.environ["METRICS_PATH"] = str(TMP / "carpeta-que-no-existe" / "metrics.jsonl")
try:
    recorder("v1", PROMPT)({"provider": "anthropic", "model": "claude-haiku-5-5", "attempt": 1})
    sigue = True
except Exception:  # cualquier excepción cuenta como FALLA, sin cortar la spec
    sigue = False
check("archivo que no se puede escribir -> no levanta", sigue)
check("archivo que no se puede escribir -> un WARNING que lo dice",
      any(n == "src.metrics" and lv == logging.WARNING and "no se pudo registrar" in m for n, lv, m in avisos.mensajes))
# La marca de la caché (fase 8): un acierto se registra con cached y sin tokens. Costo 0, no None:
# el precio se conoce y no se usó ningún token.
ACIERTO = TMP / "cache.jsonl"
os.environ["METRICS_PATH"] = str(ACIERTO)
recorder("v3", PROMPT)({"provider": "anthropic", "model": "claude-haiku-5-5", "attempt": None, "fallback_from": None,
                       "prompt_tokens": 0, "completion_tokens": 0, "latency_s": 0.001, "cached": True})
acierto = json.loads(ACIERTO.read_text(encoding="utf-8").splitlines()[0]) if ACIERTO.exists() else {}
check("un acierto de la caché: cached true, 0 tokens y costo 0 (con precio conocido)",
      (acierto.get("cached"), acierto.get("total_tokens"), acierto.get("cost_usd")) == (True, 0, 0.0))
shutil.rmtree(TMP, ignore_errors=True)  # el archivo temporal ya se leyó


# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
