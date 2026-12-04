"""Suite de evals (M1L5). Un script simple, NO pytest.

Uso esperado:
    python evals/runner.py --provider gemini --prompts v1 v2

Qué hace:
- Lee evals/dataset.jsonl (al menos 30 casos, balanceados entre las 4 categorías).
- Corre cada caso por el MISMO pipeline que la CLI (reutilizá src/, no lo copies).
- Reporta el score global y por categoría de cada versión de prompt, más la tasa
  de JSON válido.

Referencia directa: M1/Clase_M1L2/runner.py. La diferencia es que acá ya no
necesitás extraer_categoria() con rfind: el contrato Pydantic te da category.
"""
