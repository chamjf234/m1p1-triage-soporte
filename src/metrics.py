"""Observabilidad (M1L1, costo por token). Escribe data/metrics.jsonl en modo append.

Una línea por request con: timestamp, provider, model, prompt_tokens,
completion_tokens, total_tokens, latency_s y cost_usd.

Para que el costo sea auditable:
- Precios por millón de tokens (input y output) en una tabla visible, con la fuente.
- costo = prompt_tokens * precio_in / 1e6 + completion_tokens * precio_out / 1e6

Pregunta: si hubo un reintento por JSON inválido, ¿registrás una línea o dos?
"""
