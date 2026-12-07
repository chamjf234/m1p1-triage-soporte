"""Métricas de cada llamada al LLM. Esta primera pieza: cuánto cuesta (M1L1, Costo por token).

Para que el costo sea auditable (la consigna pide que alguien pueda rehacer la cuenta):
- Los precios por millón de tokens están en una tabla visible, con su fuente.
- La fórmula es la de M1L1: la entrada y la salida, cada una con su propio precio.
"""
import logging

log = logging.getLogger(__name__)

# USD por millón de tokens: (entrada, salida). Fuente: la página oficial de precios,
# https://platform.claude.com/docs/en/about-claude/pricing (consultada el 2026-12-07).
# Un modelo que no está acá no tiene costo conocido: cost_usd() devuelve None y avisa.
PRICES = {
    # ponytail: un solo tramo de precio. Haiku 5.5 cobra 0,50 / 2,50 cuando el prompt pasa los
    # 100.000 tokens de entrada, y los nuestros miden ~940. Si algún día se acerca, el precio
    # pasa a depender de prompt_tokens.
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),  # para la comparativa de modelos del extra credit
    "claude-opus-5-5": (4.00, 20.00),
    # NVIDIA no cobra en el tier que usa el proyecto (build.nvidia.com). El 0 va explícito: así
    # un modelo de NVIDIA que no está en la tabla se nota (None y un aviso) en vez de pasar
    # por gratis. Si en la sesión de dudas piden un precio de referencia, va acá.
    "nvidia/nemotron-3.5-super-vl-120b-a12b": (0.0, 0.0),
}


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
