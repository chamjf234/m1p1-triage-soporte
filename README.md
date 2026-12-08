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

**La técnica elegida es v3.** Tiene dos partes:
- **reglas de desempate escritas**, que son la política de etiquetado de Nubbix;
- **ejemplos few-shot en pares de contraste** (M1L2).

Van sobre un system prompt con rol, tarea, categorías y la descripción de cada campo. Cada versión es un
archivo de `prompts/`, y su historia está en [`prompts/CHANGELOG.md`](prompts/CHANGELOG.md).

| Versión | Técnica | Qué tiene |
|---|---|---|
| v0 | Zero-shot mínimo | El rol, la tarea, los nombres de las categorías y el formato JSON. Nada del negocio: es la línea base de medición |
| v1 | Zero-shot con contexto | v0 más Nubbix, una definición por categoría y dos reglas de seguridad. Es la de las fases 0 a 5 |
| v2 | Reglas de desempate y few-shot | v1 más la política de etiquetado en 11 reglas, 7 ejemplos de dev en pares de contraste y los campos en prosa. Se probó solo en dev |
| v3 | Reglas de desempate y few-shot | v2 más EV-024 como octavo ejemplo |

**Cómo se llegó a v3.**
- v1 falló EV-018 y EV-019 en el holdout de la fase 5. Los dos dependen de la regla "si algo del sistema falla, es technical", que v1 no tenía. v2 no suma solo esa regla: suma la política entera, juntada de las notas del dataset, para no ajustar las reglas a los casos que falló.
- Los ejemplos salen de dev y nunca del holdout. Cada versión se midió en el holdout una sola vez, con su prompt ya congelado: v1 en la fase 5, y v0 y v3 en la fase 6.
- En dev, v2 falló EV-024, un caso que v1 acertaba. Claude dijo other con confidence 0,6. Sus acciones sugieren que leyó el "¿se puede?" de un pedido de permisos como si pidiera una función que no existe.
- v3 suma ese caso como ejemplo, y nada más. En dev dio 14/14 con los dos modelos.

**El análisis se fijó antes de correr.** Se usó McNemar exacto entre las primeras corridas de Claude,
con Bonferroni para las 3 comparaciones: cuenta como significativa si p < 0,05 / 3 ≈ 0,0167.

- **v0 → v1:** 2 casos arreglados (EV-019 y EV-040) y 1 roto (EV-018), p = 1,0.
- **v0 → v3:** 2 arreglados (EV-019 y EV-040) y ninguno roto, p = 0,5.
- **v1 → v3:** 1 arreglado (EV-018) y ninguno roto, p = 1,0. No se esperaba significancia, porque v1
  ya estaba en el techo.

Ninguna diferencia es significativa. Con 32 casos y un modelo fuerte, la v0 mínima acierta casi lo
mismo que las otras. Lo que el prompt agrega se ve en dos bordes, que v0 falla en sus dos corridas:
- EV-019: una falla del sistema dentro de un problema de acceso;
- EV-040: qué incluye un plan.

**Por qué v3 y no v1.** La regla para elegir también se fijó antes de correr: v3 reemplaza a v1 si
cumple tres condiciones, y las cumplió todas.

| Condición | v3 | v1 |
|---|---|---|
| No acierta menos que v1 (aciertos con Claude) | 64/64 | 63/64 |
| No tiene respuestas inválidas | ninguna | — |
| No cuesta más del doble por acierto | USD 0,000369 (1,45 veces) | USD 0,000254 |

La regla favorece a v3 en un empate, y eso se decidió antes de correr: v3 resuelve los bordes con una
política escrita, que se puede leer y auditar, en vez de dejarlos librados a lo que el modelo infiera.
Los datos no dicen que v3 sea más exacta (p = 1,0): dicen que cumple la regla. EV-018 muestra el riesgo
de no tener la política: cambió de categoría entre las dos corridas de v1. Además, v3 es más rápida:
- lee 2,6 veces más tokens de entrada;
- pero escribe respuestas más cortas (234 tokens contra 309);
- y su p50, promediando sus dos corridas, baja de 2,9 s a 1,9 s. La salida más corta explica más o
  menos la mitad de esa diferencia.

**Limitaciones:**
- **La política sale de las notas del dataset.** Esas notas explican los casos del holdout. Es la
  especificación de la tarea, escrita antes de medir, pero los bordes del holdout quedan cubiertos por
  regla. El puntaje de v3 en los ambiguos mide si el modelo sigue la política, no si generaliza a
  bordes que la política no cubre.
- **EV-045 y EV-046 se escribieron después de ver fallar EV-018 y EV-019 en el holdout.** Son dos
  ejemplos de v2 y v3. Comparten con el holdout como mucho 3 palabras seguidas, pero la mejora en esos
  dos casos no es una estimación limpia.
- **v3 cambia tres cosas a la vez respecto de v1:** las reglas, los ejemplos y los campos en prosa. La
  diferencia es la del paquete.
- **EV-024 entró a v3 después de que v2 lo fallara en dev.** Por eso la exactitud de v3 en dev no mide
  nada: la medición es el holdout.
- **Con NVIDIA, el respaldo de la cadena, v3 no es mejor que v1:** 30/32 contra 31/32. Rompe EV-008, y
  EV-019 lo falla con las tres versiones.
- **Los casos difíciles del holdout lo son por la forma** (inglés, spanglish, tipeo), y un modelo actual
  los resuelve igual. Para ver diferencias entre prompts harían falta más casos ambiguos.

## Resultados de evals

`python -m evals.runner` corre el holdout del dataset de evaluación (`evals/dataset.jsonl`: 46 casos
etiquetados a mano, 32 de holdout y 14 de dev) con un proveedor fijo, y guarda cada corrida en
`evals/results/`. `python -m evals.report "evals/results/*.json"` vuelve a calcular el reporte sin
llamar al modelo.

Las tres versiones del prompt que corrieron en el holdout (32 casos, 8 por categoría), medidas el
2026-12-07: v0, v1 y v3 (ver "Context engineering"). La exactitud va con su intervalo de confianza
del 95% (Wilson): con 8 casos por categoría, cada porcentaje es aproximado.

| Prompt | Modelo | Corrida | Exactitud | billing | technical | account | other | JSON válido | Latencia p50 / p95 | Costo por acierto |
|---|---|---|---|---|---|---|---|---|---|---|
| v0 | Claude Haiku 5.5 | 1 | 30/32 = 93,8% (IC 79,9% a 98,3%) | 8/8 | 7/8 | 8/8 | 7/8 | 32/32 | 2,99 s / 3,45 s | USD 0,000247 |
| v0 | Claude Haiku 5.5 | 2 | 30/32 = 93,8% (IC 79,9% a 98,3%) | 8/8 | 7/8 | 8/8 | 7/8 | 32/32 | 2,85 s / 3,46 s | USD 0,000243 |
| v1 | Claude Haiku 5.5 | 1 | 31/32 = 96,9% (IC 84,3% a 99,4%) | 8/8 | 7/8 | 8/8 | 8/8 | 32/32 | 2,86 s / 3,40 s | USD 0,000259 |
| v1 | Claude Haiku 5.5 | 2 | 32/32 = 100% (IC 89,3% a 100%) | 8/8 | 8/8 | 8/8 | 8/8 | 32/32 | 2,86 s / 3,49 s | USD 0,000249 |
| v3 | Claude Haiku 5.5 | 1 | 32/32 = 100% (IC 89,3% a 100%) | 8/8 | 8/8 | 8/8 | 8/8 | 32/32 | 1,96 s / 2,55 s | USD 0,000371 |
| v3 | Claude Haiku 5.5 | 2 | 32/32 = 100% (IC 89,3% a 100%) | 8/8 | 8/8 | 8/8 | 8/8 | 32/32 | 1,80 s / 2,49 s | USD 0,000367 |
| v0 | Nemotron (NVIDIA) | 1 | 29/32 = 90,6% (IC 75,8% a 96,8%) | 8/8 | 7/8 | 8/8 | 6/8 | 32/32 | 1,53 s / 2,70 s | 0 (tier gratuito) |
| v1 | Nemotron (NVIDIA) | 1 | 31/32 = 96,9% (IC 84,3% a 99,4%) | 8/8 | 7/8 | 8/8 | 8/8 | 32/32 | 1,71 s / 3,19 s | 0 (tier gratuito) |
| v3 | Nemotron (NVIDIA) | 1 | 30/32 = 93,8% (IC 79,9% a 98,3%) | 7/8 | 7/8 | 8/8 | 8/8 | 32/32 | 1,68 s / 2,40 s | 0 (tier gratuito) |

- **Ruido** (Claude, corrida 1 contra 2): v0 y v3 no cambian ningún caso. v1 cambia EV-018, uno
  ambiguo entre billing y technical.
- **Claude contra Nemotron** (la primera corrida de cada uno): difieren en 1 caso con v0, en 2 con v1
  y en 2 con v3. McNemar exacto da p = 1,0, 1,0 y 0,5: con este dataset, los dos modelos no se
  distinguen por exactitud.
- **Umbral:** 0,70 por categoría, fijado antes de correr y usado como alerta. No quedó ninguna
  categoría bajo el umbral en ninguna corrida del holdout.
- **Las corridas de dev** de v1, v2 y v3 también están en `evals/results/`. Sirvieron para elegir
  los ejemplos y para probar cada versión antes del holdout.

## Seguridad

<!-- guardrail de entrada, guardrail de salida, ejemplo adversarial concreto -->

## Métricas y costo

<!-- formato de metrics.jsonl, tabla de precios con fuente, fórmula -->

## Decisiones técnicas y limitaciones

## Extra credit
