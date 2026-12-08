"""Métricas de cada llamada al LLM en data/metrics.jsonl (M1L1, Costo por token; M1L5, Registro
de tokens, latencia y costo).

Cada llamada al modelo suma UNA línea JSON al archivo, que nunca se reescribe (append-only). Un
reintento o un fallback son llamadas aparte, y las de una misma ejecución de la CLI comparten
request_id: el costo de un ticket es la suma de sus líneas, y la tasa de reintentos y de
fallback se puede medir (filas 4 y 5 del repaso).

Para que el costo sea auditable (la consigna pide que alguien pueda rehacer la cuenta):
- Los precios por millón de tokens están en una tabla visible, con su fuente.
- La fórmula es la de M1L1: la entrada y la salida, cada una con su propio precio.

La línea guarda números y nombres, nunca el texto del ticket ni la respuesta del modelo: el
archivo se sube a un repo público (M1L4, Manejo de PII). FIELDS filtra las claves; que los
valores sean nombres y números lo garantiza quien llama (triage: del error, solo el tipo).
"""
import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)

# USD por millón de tokens: (entrada, salida). Fuente: la página oficial de precios,
# https://platform.claude.com/docs/en/about-claude/pricing (consultada el 2026-12-07).
# Un modelo que no está acá no tiene costo conocido: cost_usd() devuelve None y avisa.
PRICES = {
    # ponytail: un solo tramo de precio. Haiku 5.5 cobra 0,50 / 2,50 cuando el prompt pasa los
    # 100.000 tokens de entrada, y los nuestros miden ~2.500 con v3. Si algún día se acerca, el precio
    # pasa a depender de prompt_tokens.
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),  # por si ANTHROPIC_MODEL cambia a Sonnet u Opus
    "claude-opus-5-5": (4.00, 20.00),
    # NVIDIA no cobra en el tier que usa el proyecto (build.nvidia.com). El 0 va explícito: así
    # un modelo de NVIDIA que no está en la tabla se nota (None y un aviso) en vez de pasar
    # por gratis. Si en la sesión de dudas piden un precio de referencia, va acá.
    "nvidia/nemotron-3.5-super-vl-120b-a12b": (0.0, 0.0),
}

# Las columnas de cada línea, en este orden (la tabla de §6 del diseño, con los nombres de la
# consigna). Lo que triage no informa queda en null: todas las líneas tienen las mismas claves,
# y lo que no está acá no se escribe nunca.
FIELDS = (
    "timestamp", "request_id", "prompt_version", "prompt_hash",
    "provider", "model", "attempt", "fallback_from", "finish", "error",
    "prompt_tokens", "completion_tokens", "total_tokens", "latency_s", "cost_usd",
    # Fase 8: true cuando la respuesta salió de la caché (src/cache.py), sin llamar al modelo.
    "cached",
)

# Calculada desde este archivo, como PROMPTS_DIR en prompts.py: funciona desde cualquier carpeta.
# La variable METRICS_PATH la cambia: las specs escriben en un archivo temporal y no ensucian
# el registro real.
DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "metrics.jsonl"


def cost_usd(model: str, prompt_tokens: int | None, completion_tokens: int | None) -> float | None:
    """Costo en USD de UNA llamada, con la fórmula de M1L1.

    Devuelve None, nunca 0, cuando no se puede saber: si faltan los tokens (la llamada falló,
    o el proveedor no informó usage) o si el modelo no tiene precio en la tabla. Un 0 se
    sumaría como "gratis" sin que nadie se entere (M1L1, El costo de streaming no se calcula solo).
    """
    if prompt_tokens is None or completion_tokens is None:
        return None
    if model not in PRICES:
        # WARNING y no ERROR (M0L2, Logging): la respuesta sale igual; lo que falta es un dato.
        log.warning("el modelo %s no tiene precio en metrics.PRICES: su costo queda en null", model)
        return None
    price_in, price_out = PRICES[model]
    cost = prompt_tokens * price_in / 1_000_000 + completion_tokens * price_out / 1_000_000
    # round, por el ruido de los float: 940 y 300 tokens con Haiku dan 0.00024399999999999997.
    # 8 decimales alcanzan: los precios por millón tienen hasta 2 decimales, así que cada token
    # cuesta un múltiplo de USD 0,00000001 y el costo exacto entra en 8 decimales.
    return round(cost, 8)


def prompt_hash(prompt: dict) -> str:
    """Huella del texto que recibe el modelo (el system y la plantilla user), sin el ticket.

    Si alguien edita prompts/v1.yaml en vez de crear una v2, prompt_version sigue diciendo
    "v1" pero el hash cambia: la edición queda a la vista (M1L2: nunca se edita la versión
    anterior). Las notas y la fecha del YAML no entran, porque el modelo no las lee.
    """
    # Una lista en JSON, y no los dos textos pegados: así "ab" + "c" no da lo mismo que "a" + "bc".
    texto = json.dumps([prompt["system"], prompt["user"]])
    # 12 caracteres alcanzan para distinguir un puñado de versiones, y la línea se lee mejor.
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:12]


def recorder(prompt_version: str, prompt: dict):
    """Arma el registro de UNA ejecución y devuelve record(call), la función que triage()
    llama después de cada llamada al LLM.

    record es una closure: una función definida acá adentro que, cuando recorder() termina,
    sigue recordando path y context. Así main.py arma el contexto una sola vez, y triage solo
    informa lo que pasó en cada llamada, sin saber que existe un archivo.
    """
    path = Path(os.getenv("METRICS_PATH") or DEFAULT_PATH)
    context = {
        # Aleatorio (uuid4): no hace falta coordinar con nadie para que no se repita.
        "request_id": uuid.uuid4().hex,
        "prompt_version": prompt_version,
        "prompt_hash": prompt_hash(prompt),
    }

    def record(call: dict) -> None:
        line = {**context, **call}
        # ISO-8601 en UTC, como pide M1L4 para los logs: se lee y se ordena igual en cualquier país.
        # Se toma al registrar la llamada, es decir, cuando termina (no cuando empezó).
        line["timestamp"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        tokens = (line.get("prompt_tokens"), line.get("completion_tokens"))
        line["total_tokens"] = None if None in tokens else sum(tokens)
        line["cost_usd"] = cost_usd(line.get("model"), *tokens)
        try:
            # "a" de append: cada ejecución suma líneas y nunca pisa las anteriores.
            # ponytail: sin lock. En Windows, dos procesos (o hilos) que escriben a la vez pueden
            # pisarse una línea (medido). Si el runner de la fase 5 corre en paralelo: un
            # METRICS_PATH por proceso, o un lock.
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps({key: line.get(key) for key in FIELDS}) + "\n")
        except OSError as error:
            # La respuesta ya está pagada: mejor perder una métrica que perder la respuesta.
            log.warning("no se pudo registrar la métrica en %s: %s", path, error)

    return record
