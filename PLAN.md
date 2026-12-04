# M1P1: CLI de triage de soporte para Nubbix

Hoja de ruta del proyecto. El método de trabajo está en el `CLAUDE.md` de `AI Engineer Henry/`.
En cada paso, Claude construye la referencia en esta carpeta y te la explica conectándola con
las clases. Después la replicas en `M1P1-practica/` con la guía de `docs/guias/`. Cada fase tiene
su plan detallado en `docs/superpowers/plans/`, que se escribe cuando le llega el turno.

## Qué hay que entregar (resumen de la consigna)

Una CLI que recibe un ticket en texto libre y devuelve un JSON validado
`{answer, confidence, category, actions}`, con `category ∈ {billing, technical, account, other}`.

| Pieza | Archivo | Fase |
|---|---|---|
| Contrato Pydantic + reintento ante JSON inválido | `src/schemas.py`, `src/triage.py` | 0, 1 |
| Cliente con ≥2 proveedores, errores y backoff | `src/providers.py` | 0, 1, 3 |
| ≥2 prompts versionados en YAML | `prompts/*.yaml`, `src/prompts.py` | 0, 5 |
| Métricas por request (tokens, latencia, costo) | `src/metrics.py` → `data/metrics.jsonl` | 2 |
| Guardrail de entrada + guardrail de salida | `src/guardrails.py` | 6 |
| Dataset ≥30 casos + runner con score global y por categoría | `evals/dataset.jsonl`, `evals/runner.py` | 4 |
| README con setup, técnica elegida, tabla de evals y decisiones | `README.md` | 7 |
| Extra credit (al menos 1): FastAPI, caché MD5, LLM-as-judge o comparativa de modelos | — | 7 |
| Bonus: 10 prompts adversariales con la mitigación medida | `evals/adversarial.jsonl` | 6 |

Se aprueba con 70/100, y el extra credit cuenta en la rúbrica.

## Fases

| Fase | Qué queda funcionando | Clases | Estado |
|---|---|---|---|
| 0 | Tu réplica de lo ya construido: contrato, prompt v1 y CLI con NVIDIA | M0L2, M1L1, M1L2, M1L3 | **Siguiente** |
| 1 | Contrato garantizado: JSON válido siempre, o un código de salida claro | M1L3, M1L1, M0L2 | Plan listo |
| 2 | Métricas por request en `data/metrics.jsonl` | M1L1, M1L5 | Pendiente |
| 3 | Gemini como segundo proveedor | M1L1, M0L1 | Pendiente |
| 4 | Dataset de 30+ casos y runner de evals | M1L5 | Pendiente |
| 5 | Prompt v2 comparada con v1 | M1L2, M1L3 | Pendiente |
| 6 | Guardrails de entrada y salida + 10 adversariales | M1L4 | Pendiente |
| 7 | Entrega: README, extra credit, clon limpio | — | Pendiente |

Las secciones de Notion que se citan abajo son las de las páginas M0 y M1 (lecturas M1L1 a M1L5).

### Fase 0: replicar lo ya construido

Los pasos 1 y 2 ya están en la referencia y se verificaron el 2026-12-03:

- Spec del contrato: 23/23.
- 14 tickets reales: los 14 con JSON válido y 11/11 categorías correctas.

Esta fase la haces tú. Reconstruyes ese código en `M1P1-practica/` con una guía por tarea. No
lleva plan aparte porque no se escribe código nuevo.

| Tarea | Qué construyes | Secciones de Notion | Guía |
|---|---|---|---|
| 0.1 | `.venv`, `requirements.txt`, `.env` y `src/schemas.py` contra `tests/check_schemas.py` (23/23) | M0L2 → Ambientes virtuales y Requirements; Variables de entorno. M1L3 → Validación con Pydantic | `docs/guias/0.1-entorno-y-contrato.md` |
| 0.2 | `prompts/v1.yaml` y `src/prompts.py` | M1L2 → System prompts y roles; Plantillas y versionado de prompts. M1L4 → Inyección directa (por qué el ticket va delimitado) | `docs/guias/0.2-prompt-versionado.md` |
| 0.3 | `src/providers.py` (NVIDIA) y `src/main.py` | M1L1 → Familias de modelos y sus APIs; Sampling, temperatura y top-p; Rate limits y manejo de errores; Costo por token | `docs/guias/0.3-proveedor-y-cli.md` |

Antes de la guía 0.3 se corrige un comentario de `providers.py` que dice "casi 6 veces el costo".
Lo que se multiplica casi por 6 son los tokens de salida; el costo total sube unas 3 o 4 veces.

### Fase 1: contrato garantizado

Plan: [`docs/superpowers/plans/2026-12-04-fase-1-contrato-garantizado.md`](docs/superpowers/plans/2026-12-04-fase-1-contrato-garantizado.md).

Tiene tres tareas:

1. Structured output en el proveedor.
2. Validación con reintento en `src/triage.py`.
3. Una CLI con códigos de salida, JSON en ASCII y logging.

Resuelve los hallazgos 1, 2, 3 y 5 de la verificación.

Clases:

- M1L3 → JSON Schema y modo JSON; Validación con Pydantic; Tool use / function calling;
  Reintentos ante parsing fallido; Errores tipados.
- M1L1 → Rate limits y manejo de errores.
- M0L2 → Manejo de excepciones; Logging.

### Fase 2: métricas

Una línea JSON por request en `data/metrics.jsonl`, con tokens, latencia y costo en USD.

Clases:

- M1L1 → Costo por token.
- M1L5 → Registro de tokens, latencia y costo.
- M0L2 → Logging.

Antes de empezar hay que decidir dos cosas (ver las preguntas para la sesión de dudas):

- Cómo se calcula el costo de un tier gratuito.
- Si cada reintento escribe su propia línea.

### Fase 3: segundo proveedor (Gemini)

`GeminiProvider`, con el mismo `complete(messages, schema)`. Con `--provider gemini` cambia el
proveedor sin tocar `triage.py`. El router con fallback es opcional.

Clases:

- M1L1 → Familias de modelos y sus APIs; Patrón de Router con fallback.
- M0L1 → Dependency Inversion Principle.

Hace falta: `GEMINI_API_KEY` y `GEMINI_MODEL` en `.env`. Todavía no están.

### Fase 4: dataset y runner de evals

- `evals/dataset.jsonl`: 30+ casos balanceados, con un campo de dificultad.
- `evals/runner.py`: un script simple que reporta la exactitud global y por categoría.

Clases: M1L5 → Datasets de evaluación; Exact match vs LLM-as-judge; Umbrales y regresiones.

Los ejemplos de la consigna salen 11/11, así que hacen falta casos difíciles: ambiguos,
spanglish, sin tildes, enojados, multi-tema. Si no, la comparación de prompts queda en el techo.

### Fase 5: prompt v2

`prompts/v2.yaml` (few-shot), comparada contra v1 con el runner, y un changelog con la decisión.

Clases:

- M1L2 → Few-shot; Chain-of-thought; Plantillas y versionado de prompts (el changelog).
- M1L3 → Una instrucción que queda obsoleta sin que nadie la borre. Con structured output, el
  formato JSON que v1 pide en el prompt sobra; v2 permite medir si quitarlo cambia algo.

### Fase 6: guardrails y adversariales

- `src/guardrails.py`, con un guardrail de entrada y uno de salida.
- `evals/adversarial.jsonl`: 10 prompts, con la mitigación medida.
- Se mide que los casos legítimos no se rompan.

Clases: M1L4 → Prompt injection directa e indirecta; Jailbreaks; Moderación de entrada y salida;
Guardrails básicos; Manejo de PII.

Antes de empezar hay que tomar la decisión 3.

### Fase 7: entrega

- README completo.
- Extra credit (decisión 4).
- `requirements.txt` con versiones fijadas y Python 3.10+ documentado.
- Prueba de clon limpio y repo público.

## Decisiones

1. **Proveedores: decidido (2026-12-03).** Gemini + NVIDIA. Anthropic (USD 4 de crédito) queda
   solo como respaldo.
2. **Cómo forzar el JSON: decidido (2026-12-04).** Structured output con `response_format`
   `json_schema`, generado desde `TriageResponse.model_json_schema()`. Restringe la salida igual
   que tool calling (está medido) y cuesta 334 tokens de entrada contra 762. La validación con
   Pydantic y el reintento se mantienen.
3. **Qué hace la CLI si el guardrail de entrada bloquea** (fase 6). Hay dos opciones:
   - Devolver un error.
   - Devolver un JSON válido con `category=other` y la acción "escalar a humano".

   El contrato dice que la salida siempre tiene la misma forma, y eso empuja hacia la segunda.
4. **Qué extra credit** (fase 7). La comparativa de modelos sale casi gratis, porque el runner
   va a tener `--provider`. La caché MD5 también es chica.

## Pendientes de la verificación del 2026-12-03

| # | Hallazgo | Se resuelve en |
|---|---|---|
| 1 | En Windows, stdout hacia un pipe o un archivo sale en cp1252: corrompe las tildes, y un emoji tira la CLI | Fase 1, tarea 3 |
| 2 | Un `LLM_PROVIDER` inválido termina en `KeyError` | Fase 1, tarea 3 |
| 3 | Los errores de configuración y de API terminan en traceback | Fase 1, tareas 1 y 3 |
| 4 | Comentario de costo inexacto en `providers.py` | Fase 0, antes de la guía 0.3 |
| 5 | stderr muestra "nvidia/nvidia/..." | Fase 1, tarea 2 |
| 6 | El código exige Python 3.10+ y `requirements.txt` no fija versiones | Fase 7 |
| 7 | `confidence` se satura en 0.95 | Pregunta para la sesión de dudas |

## Preguntas para la sesión de dudas

- ¿Cómo esperan que se calcule `cost_usd` con un modelo o tier gratuito? ¿Vale usar el precio
  de lista del modelo equivalente, aclarando la fuente?
- ¿`confidence` debe salir del propio modelo (autorreportada) o puede calcularse de otra forma?
  ¿Importa que el modelo no esté calibrado?
- Si el guardrail bloquea un ticket, ¿la salida igual tiene que cumplir el contrato JSON?
- ¿Cómo se puntúan `answer` y `actions` en los evals, o alcanza con la exactitud de `category`?
  LLM-as-judge figura como extra credit.
- Si hay un reintento por JSON inválido, ¿en `metrics.jsonl` va una línea por llamada al LLM
  o una por request de la CLI?
- ¿El dataset puede generarse con ayuda de un LLM si después lo reviso y etiqueto a mano?
- ¿Hay una fecha de entrega? No figura en Notion.
