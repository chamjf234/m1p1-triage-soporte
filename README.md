# Nubbix Triage CLI

Servicio que clasifica tickets de soporte en texto libre y devuelve un JSON validado
`{answer, confidence, category, actions}`.

> En desarrollo: cada sección se completa a medida que la pieza funciona.

## Setup

<!-- venv, pip install -r requirements.txt, copiar .env.example a .env -->

## Uso

<!-- comando de ejemplo + JSON de respuesta real -->

## Arquitectura

<!-- una línea por archivo de src/ y el flujo de un request -->

## Context engineering: técnica elegida y por qué

<!-- v1 vs v2: qué cambió, qué hipótesis, qué dijeron los evals -->

## Resultados de evals

`python -m evals.runner` corre el holdout del dataset de evaluación (`evals/dataset.jsonl`: 46 casos
etiquetados a mano, 32 de holdout y 14 de dev) con un proveedor fijo, y guarda cada corrida en
`evals/results/`. `python -m evals.report "evals/results/*.json"` vuelve a calcular el reporte sin
llamar al modelo.

Prompt v1 sobre el holdout (32 casos, 8 por categoría), medido el 2026-12-07. La exactitud va con su
intervalo de confianza del 95% (Wilson): con 8 casos por categoría, cada porcentaje es aproximado.

| Modelo | Corrida | Exactitud | billing | technical | account | other | JSON válido | Latencia p50 / p95 | Costo por acierto |
|---|---|---|---|---|---|---|---|---|---|
| Claude Haiku 5.5 | 1 | 31/32 = 96,9% (IC 84,3% a 99,4%) | 8/8 | 7/8 | 8/8 | 8/8 | 32/32 | 2,86 s / 3,40 s | USD 0,000259 |
| Claude Haiku 5.5 | 2 | 32/32 = 100% (IC 89,3% a 100%) | 8/8 | 8/8 | 8/8 | 8/8 | 32/32 | 2,86 s / 3,49 s | USD 0,000249 |
| Nemotron (NVIDIA) | 1 | 31/32 = 96,9% (IC 84,3% a 99,4%) | 8/8 | 7/8 | 8/8 | 8/8 | 32/32 | 1,71 s / 3,19 s | 0 (tier gratuito) |

- Ruido (Claude, corrida 1 contra 2): 1 caso cambió de categoría, EV-018, uno ambiguo entre billing
  y technical.
- Claude contra Nemotron (la primera corrida de cada uno): 2 casos distintos, uno para cada lado.
  McNemar exacto da p = 1,0: con este dataset, los dos modelos no se distinguen por exactitud.
- Umbral: 0,70 por categoría, fijado antes de correr y usado como alerta. Bajo el umbral: ninguna.

## Seguridad

<!-- guardrail de entrada, guardrail de salida, ejemplo adversarial concreto -->

## Métricas y costo

<!-- formato de metrics.jsonl, tabla de precios con fuente, fórmula -->

## Decisiones técnicas y limitaciones

## Extra credit
