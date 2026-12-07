# Diseño: Claude como proveedor principal y NVIDIA como respaldo

Fecha: 2026-12-06. Estado: **para revisar**. Reemplaza la decisión 1 de `PLAN.md` (Gemini + NVIDIA).

Este documento fija el diseño de punta a punta. Cada fase sigue teniendo su propio plan detallado
en `docs/superpowers/plans/`, que se escribe cuando le llega el turno.

## 1. Contexto

- La consigna pide un cliente con al menos 2 proveedores, manejo de errores y backoff.
- Hasta hoy el plan era Gemini + NVIDIA, con Anthropic (USD 4 de crédito) solo como respaldo.
  Agregaste `ANTHROPIC_API_KEY` al `.env` y quieres que Claude sea el principal y NVIDIA el
  secundario.
- Lo verifiqué el 2026-12-06 sin gastar crédito, porque `models.retrieve` y `count_tokens` son
  gratis:
  - La key autentica y tiene acceso a Haiku, Sonnet y Opus 5.5.
  - El prompt v1 más un ticket mide entre 509 y 515 tokens de entrada.
  - Con el schema del contrato como structured output, mide 896 tokens en Haiku.
- Lo ya construido (contrato, prompt v1 y CLI con NVIDIA) no cambia, y la fase 0 tampoco.

## 2. Decisiones

### D1. Haiku 5.5 como principal y NVIDIA como secundario; Gemini queda fuera

Se estima con ~900 tokens de entrada (prompt + schema) y entre 200 y 500 de salida por ticket.

| Modelo | USD por 1M tokens (entrada / salida) | USD por ticket | Todo el proyecto (~350 llamadas) |
|---|---|---|---|
| `claude-haiku-5-5` | 0,10 / 0,50 | ~0,0002 a 0,0003 | ~0,07 a 0,12 |
| `claude-sonnet-5-5` | 2 / 10 | ~0,004 a 0,007 | ~1,3 a 2,4 |
| `claude-opus-5-5` | 4 / 20 | ~0,008 a 0,014 | ~2,7 a 4,8 (puede pasarse del crédito) |
| NVIDIA Nemotron | tier gratuito | 0 | 0 |

**Por qué Haiku:**

- La tarea es clasificar en 4 categorías y redactar una respuesta corta. Nemotron sin
  razonamiento ya acierta 11/11 en los ejemplos de la consigna, así que no hay evidencia de que
  haga falta un modelo grande.
- Con USD 4, Haiku alcanza para el proyecto unas 40 veces.
- Sonnet también entra en el crédito, pero se come la mitad sin una ganancia medida.
- Opus, además de caro, no permite apagar el razonamiento: solo bajar `effort`.
- **Cuándo cambiaría:** si en la fase 5 Haiku queda corto en algún tipo de caso. La comparación
  natural es correr Sonnet en ese subconjunto, y además sirve como extra credit.

**Razonamiento apagado por defecto (`ANTHROPIC_EFFORT=none`).** Haiku 5.5 trae el razonamiento
adaptativo prendido. Lo apagamos por lo mismo que `NVIDIA_REASONING_EFFORT=none`: costo y
latencia, sin evidencia de que ayude.

La variable usa los mismos valores que la de NVIDIA, así que hay un solo modelo mental para los
dos proveedores. Según la doc del SDK (confirmado el 2026-12-06):

- **`none`** se traduce en `thinking={"type": "disabled"}`. Solo es válido con `effort` en
  `high` o menos, y no mandamos `effort`, así que queda el default (`medium`).
- **`low`, `medium` y `high`** se mandan como `output_config={"effort": ...}`, con el
  razonamiento adaptativo.

La doc recomienda `effort` como palanca, en lugar de apagar el razonamiento: con `low` el modelo
piensa poco y puede saltarse el razonamiento en los pedidos simples. Por eso la fase 1 mide
`none` contra `low`. El experimento completo va en la fase 6.

**Por qué NVIDIA queda y Gemini no:**

- La consigna pide al menos 2 proveedores.
- NVIDIA ya está construido, verificado y es gratis.
- Un tercer proveedor suma código, una key y un SDK sin sumar a la nota.

### D2. Fallback automático de Claude a NVIDIA, solo ante errores de disponibilidad

Opciones:

- **(a) Fallback automático ante errores de disponibilidad. Elegida.**
- **(b) Sin fallback, solo `--provider`.** Es más simple y también cumple la consigna. Pero si se
  acaba el crédito de Anthropic, la CLI deja de andar hasta que alguien cambie la configuración.
- **(c) Fallback ante cualquier error. Descartada**, por dos razones:
  - Esconde bugs y errores de configuración: podrías correr con NVIDIA sin enterarte.
  - Ante un refusal, mandar el mismo ticket a otro modelo es saltarse una barrera de seguridad.

Las reglas exactas están en §4. `--provider X` fija un solo proveedor, sin fallback: sirve para
depurar y para las evals.

### D3. Structured output nativo en cada proveedor, con Pydantic como árbitro

- **NVIDIA:** `response_format` `json_schema`. Es la decisión 2 de `PLAN.md`, ya medida.
- **Claude:** `output_config={"format": {"type": "json_schema", "schema": ...}}`, con el schema
  generado desde `TriageResponse`.
- Los dos devuelven texto. `src/triage.py` lo valida con Pydantic en modo estricto (fila 1 del
  repaso) y reintenta si falla. Así hay un solo lugar que valida, sea cual sea el proveedor.

**Alternativa descartada para Claude: `client.messages.parse(output_format=TriageResponse)`.**
Devuelve el objeto ya validado, pero tiene tres problemas:

1. El proveedor pasaría a conocer el modelo de dominio.
2. Se validaría dos veces.
3. NVIDIA igual devuelve texto, así que `triage.py` tendría que recibir la respuesta de dos formas
   distintas.

No usarlo no cuesta código propio. `anthropic.transform_schema()`, que trae el SDK instalado,
arma una copia del schema que la API acepta (fase 2, tarea 1).

**Por qué Pydantic se queda aunque haya structured output.** Medido el 2026-12-06 con
`count_tokens`, la API de Claude exige `"additionalProperties": false` y rechaza `minimum` y
`maximum`. `count_tokens` no rechazó `minLength`, aunque la documentación lo lista como no soportado. `transform_schema` pasa esos límites a la descripción de cada
campo, así que Claude los lee pero no los garantiza. Que `confidence` vaya de 0 a 1 y que
`answer` no esté vacío lo hace cumplir Pydantic.

**Dato medido.** Con `count_tokens`, el schema sube la entrada de 515 a 896 tokens (+381). O sea,
con Claude el schema entra al prompt y el modelo lo ve. Con NVIDIA no lo ve (fila 10 del repaso).
Esos tokens cuestan ~USD 0,00004 por llamada. Con `transform_schema`, el schema suma ~433 tokens
de entrada (455 contra 22 en un pedido mínimo, medido con `count_tokens`). Con el prompt v1, la
llamada real de la fase 2 dio `in=940`. La diferencia con los +381 de arriba sale del schema:
aquella medición lo mandaba sin ningún límite, y `transform_schema` los pasa como texto a la
descripción de cada campo. Medido el 2026-12-07 con `count_tokens`, el prompt v1 y el mismo
ticket: 509 sin schema, 896 sin límites y 941 con `transform_schema`.

### D4. Las evals corren con un proveedor fijo, y dos veces con Claude

- El runner nunca usa fallback. Si a mitad de corrida respondiera NVIDIA, el score mezclaría
  dos modelos.
- Con Haiku 5.5 no se puede mandar `temperature`. El SDK 2.x ya no tiene el parámetro, y la API
  lo rechaza con cualquier valor: la versión `2026-10-21`, que es la que manda el SDK, responde
  `400 temperature: Extra inputs are not permitted` (verificado el 2026-12-06). No hay
  `temperature=0`, así que dos corridas del mismo prompt pueden diferir.
- Por eso, con Claude cada versión del prompt se corre dos veces y se reporta cuántos casos
  cambian entre una corrida y la otra. Esa es la línea de base del ruido: una diferencia entre v1
  y v2 más chica que esa no dice nada.

## 3. Arquitectura

```text
main.py ──> triage.py ─────────────────> providers.py
 (CLI)      valida, reintenta y          AnthropicProvider ─> SDK anthropic
            recorre la cadena            NvidiaProvider    ─> SDK openai, contra NVIDIA
               │
               └──> metrics.py (fase 4): una línea por llamada al LLM
```

| Unidad | Qué hace | De qué depende |
|---|---|---|
| `providers.py` | Una clase por proveedor, todas con `complete(messages, schema) -> LLMResult` (el `schema` entra en la fase 2). Cada una traduce nuestros mensajes al formato de su API, y los errores de su SDK a los nuestros (§4) | Su SDK |
| `triage.py` | Valida con Pydantic, reintenta con el error (hasta 3 intentos, como `max_intentos=3` en M1L3) y recorre la cadena de proveedores | La interfaz `complete()`, no un proveedor concreto |
| `main.py` | Lee los argumentos y el `.env`, arma la cadena, llama a `triage()` y traduce cada error a un código de salida | `triage.py` |
| `metrics.py` | Escribe `data/metrics.jsonl` | Nada |

**`LLMResult` suma un campo en la fase 2, `finish`.** Dice por qué terminó el modelo, con los mismos valores
para los dos proveedores:

| Valor | Significa |
|---|---|
| `"stop"` | Terminó normalmente |
| `"length"` | Se cortó por `max_tokens` |
| `"refusal"` | Se negó a responder (en NVIDIA, `content_filter`) |
| `"other"` | Cualquier otro motivo |

Resuelve la fila 3 del repaso.

**Traducción de mensajes (el patrón adaptador).**

- `build_messages()` sigue devolviendo `[{"role": "system", ...}, {"role": "user", ...}]`.
- La API de Claude no acepta el rol system dentro de `messages`. Por eso `AnthropicProvider` lo
  saca de la lista y lo pasa en el parámetro `system=`.
- El resto del código no se entera.

**El router es un bucle de ~10 líneas en `triage.py`, no una clase.** La lectura (M1L1 → Patrón
de Router con fallback) muestra una clase `Router`. Pero aclara que lo central es el contrato
común de los proveedores, y el hands-on lo escribe como una función.

```python
for i, provider in enumerate(chain):
    try:
        return _triage_with(provider, ticket, prompt)  # valida y reintenta con ESE proveedor
    except ProviderUnavailable as e:
        if i == len(chain) - 1:
            raise
        log.warning("fallback: %s no disponible (%s); sigo con %s", provider.name, e, chain[i + 1].name)
```

El orden importa: los reintentos de contrato van dentro de un proveedor, y el fallback va
afuera.

- Un JSON inválido se corrige pidiéndoselo de nuevo al mismo modelo.
- Un proveedor caído no se arregla insistiendo.

## 4. Errores, fallback y códigos de salida

Hay dos capas de reintento:

1. **El SDK.** Reintenta solo los errores transitorios (conexión, timeouts, 408, 409, 429 y
   ≥500), con backoff exponencial y respetando `retry-after`.
2. **El fallback.** Recién cuando el SDK se rinde, el error llega a nuestro código y decidimos si
   pasamos al siguiente proveedor.

| Qué pasó | Error nuestro | ¿Pasa al siguiente proveedor? | Código de salida |
|---|---|---|---|
| 429, 529, 5xx, timeout o sin conexión, después de los reintentos del SDK | `ProviderUnavailable` | Sí | 1 |
| Sin crédito (402 `billing_error`, o el 400 por límite de gasto) | `OutOfCredit`, subclase de `ProviderUnavailable` | Sí | 2 |
| Falta la key o el modelo, o la API responde 401 o 403 | `ConfigError` | No: un error de configuración tiene que verse, no taparse | 2 |
| 400, 404, 413 o 422: la request está mal armada | `ProviderError` | No: es un bug nuestro, y NVIDIA tampoco lo arreglaría | 2 |
| El modelo se negó (`finish="refusal"`) | `ModelRefusal` | No: sería saltarse una barrera de seguridad | 3 |
| El JSON sigue inválido después de 3 intentos | `ContractError` | No: es un problema del prompt o del schema, no de disponibilidad | 2 |
| Ticket vacío o demasiado largo | `InvalidTicketError` | No se llamó a ningún modelo | 2 |

Si hubo fallback, el código de salida es el del último error.

| Código | Qué significa | Qué hace quien llama |
|---|---|---|
| 0 | Hay un JSON válido en stdout | Lo usa |
| 1 | Ningún proveedor estuvo disponible | Reintenta más tarde |
| 2 | Hay que corregir algo: la entrada, la configuración, el crédito, el código o el prompt | No reintenta igual |
| 3 | El modelo se negó | Deriva el ticket a un humano |

**El código 3 es provisorio.** En la fase 7 el refusal pasa a ser un JSON válido con
`category="other"` y la acción de escalar (decisión 3 de `PLAN.md`).

**Esto reemplaza el criterio del plan viejo** (2 = no se llamó al modelo, 1 = se llamó y falló).
Resuelve la fila 8 del repaso: el código separa lo transitorio de lo permanente, que es lo que
necesita saber quien llama para decidir si reintenta.

**Por qué `OutOfCredit` es subclase de `ProviderUnavailable`.**

- Para el fallback son lo mismo: este proveedor no puede atender, así que se prueba el siguiente.
- Para quien llama no lo son: reintentar más tarde no carga crédito.
- Por eso el bucle atrapa la clase base y `main.py` mira la subclase.

**Se clasifica por el `error.type` del cuerpo de la respuesta, no solo por el código HTTP.** El
límite de gasto devuelve 400, el mismo código que un bug nuestro.

## 5. Configuración (`.env`)

Así queda `.env.example` al terminar la fase 3:

```text
LLM_PROVIDERS=anthropic,nvidia     # la cadena; el primero es el principal (desde la fase 3)
ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=claude-haiku-5-5
ANTHROPIC_EFFORT=none              # none | low | medium | high (como NVIDIA_REASONING_EFFORT)
NVIDIA_API_KEY=
NVIDIA_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b
NVIDIA_REASONING_EFFORT=none
```

- **Fases 1 y 2:** sigue `LLM_PROVIDER`, con un solo proveedor y `anthropic` por defecto.
- **Fase 3:** `LLM_PROVIDER` se reemplaza por `LLM_PROVIDERS`. No se agrega antes porque, sin
  fallback, una lista no tiene uso.
- `--provider X` gana sobre el `.env` y deja la cadena en `[X]`.
- Un nombre de proveedor desconocido termina con un mensaje claro y código 2 (fila 2 de la
  verificación).
- `ANTHROPIC_MODEL` es configurable por las mismas razones que `NVIDIA_MODEL`: la comparación de
  modelos del extra credit y que los modelos se deprecan.
- Claude no recibe `temperature`. NVIDIA sigue con `temperature=0`.

## 6. Métricas (fase 4)

Va una línea por llamada al LLM (fila 5 del repaso), con estos campos:

| Campo | Qué guarda |
|---|---|
| `ts` | Fecha y hora |
| `request_id` | Uno por ejecución de la CLI: agrupa los reintentos y el fallback |
| `provider`, `model` | Quién respondió |
| `prompt_version` y un hash del prompt armado | Qué prompt se usó (fila 4) |
| `attempt` | Número de intento |
| `fallback_from` | De qué proveedor vino el fallback, o `null` |
| `input_tokens`, `output_tokens` | En Claude, la salida incluye los tokens de razonamiento, que se cobran como salida |
| `finish` | Por qué terminó el modelo |
| `latency_s` | Latencia |
| `cost_usd` | Costo |
| `error` | Tipo de error, o `null` |

`cost_usd` sale de una tabla de precios por modelo, visible en `metrics.py` y con la fuente.
Para NVIDIA, que es gratis, cómo calcularlo sigue siendo una pregunta para la sesión de dudas.

## 7. Presupuesto

| Uso | Llamadas | Costo con Haiku (USD) |
|---|---|---|
| Checkpoints de desarrollo (fases 1 a 4) | ~50 | ~0,015 |
| Evals: ~40 casos × 2 prompts × 2 corridas | ~160 | ~0,05 |
| Adversariales: 10 casos × 2 (sin y con guardrails) | ~20 | ~0,006 |
| Reintentos, pruebas repetidas y margen | ~120 | ~0,035 |
| **Total** | **~350** | **~0,10** |

- **Extra credit opcional:** Sonnet 5.5 en el dataset, una corrida (~40 llamadas), cuesta unos
  USD 0,20.
- **El crédito prepago es un tope duro.** Si se acaba, Claude devuelve un error de facturación y
  la CLI sigue con NVIDIA (§4).
- **Cada plan de fase declara de antemano** sus llamadas pagas y cuánto cuestan.

## 8. Pruebas

- **Sin API.** Son specs `tests/check_*.py` con proveedores falsos: gratis, rápidas y siempre
  iguales.
  - Un falso que levanta cada error de §4 prueba cada fila de la tabla de fallback.
  - Otro que devuelve JSON inválido prueba los reintentos.
- **Con la API, sin costo.** `count_tokens`, `models.retrieve` y las requests que fallan antes de
  generar (401, 400) no consumen tokens.
  - La caída de un proveedor se simula apuntando su cliente a una dirección inalcanzable. El SDK
    reintenta, falla con un error de conexión y tiene que saltar el fallback.
- **Checkpoints pagos.** Solo para lo que no se ve de otra forma: los tokens reales de salida, la
  latencia y que el structured output funcione de verdad. Con Haiku, cada llamada cuesta unos
  USD 0,0003.

## 9. Hoja de ruta

| Fase | Qué queda funcionando | Clases (Notion) |
|---|---|---|
| 0 | Tu réplica de lo ya construido: contrato, prompt v1 y CLI con NVIDIA. No cambia | M0L2, M1L1, M1L2, M1L3 |
| 1 | Claude como proveedor principal: `AnthropicProvider` con la misma interfaz y `--provider anthropic\|nvidia` | M1L1 → Familias de modelos y sus APIs; Sampling, temperatura y top-p; Costo por token. M0L1 → Dependency Inversion Principle |
| 2 | Contrato garantizado con los dos proveedores: structured output, validación con reintento, errores tipados y códigos de salida | M1L3 → JSON Schema y modo JSON; Validación con Pydantic; Tool use / function calling; Reintentos ante parsing fallido; Errores tipados. M1L1 → Rate limits y manejo de errores. M0L2 → Manejo de excepciones; Logging |
| 3 | Fallback de Claude a NVIDIA con las reglas de §4 | M1L1 → Patrón de Router con fallback; Rate limits y manejo de errores |
| 4 | Métricas por llamada en `data/metrics.jsonl` | M1L1 → Costo por token. M1L5 → Registro de tokens, latencia y costo. M0L2 → Logging |
| 5 | Dataset de 30+ casos y runner de evals | M1L5 → Datasets de evaluación; Exact match vs LLM-as-judge; Umbrales y regresiones |
| 6 | Prompt v2 comparada con v1 | M1L2 → Few-shot; Chain-of-thought; Plantillas y versionado de prompts. M1L3 |
| 7 | Guardrails de entrada y salida, y 10 adversariales | M1L4 → Prompt injection directa e indirecta; Jailbreaks; Moderación de entrada y salida; Guardrails básicos; Manejo de PII |
| 8 | Entrega: README, extra credit y prueba de clon limpio | — |

## 10. Lo que falta medir o confirmar

| Qué | Cómo | Fase | Costo (USD) |
|---|---|---|---|
| Tokens de salida y latencia reales de Haiku, con `ANTHROPIC_EFFORT` en `none` y en `low` | 3 tickets × 2 configuraciones | 1 | < 0,003 |
| ~~El parámetro para apagar el razonamiento~~ **Resuelto con la doc:** `thinking={"type": "disabled"}`, válido con `effort` en `high` o menos. `temperature`, **verificado el 2026-12-06:** el SDK 2.17 no tiene el parámetro (`TypeError` antes de llamar), y mandado por `extra_body` la API responde 400 con cualquier valor | — | 1 | 0 |
| El valor de `max_tokens` | Sale de la primera fila, con margen | 1 | 0 |
| ~~Si la API rechaza o ignora `minimum`, `maximum` y `minLength` en el schema~~ **Resuelto el 2026-12-06 con `count_tokens` (gratis)** | — | 2 | 0 |
| El `error.type` cuando se acaba el crédito. **A medias:** según la doc, 402 es `billing_error` (`e.type` en el SDK). Falta el tipo del 400 por límite de gasto | La doc de errores de la API | 3 | 0 |
| ~~Cómo simular la caída~~ **Resuelto con la doc:** `base_url=` en el cliente, o la variable `ANTHROPIC_BASE_URL` | — | 3 | 0 |

## 11. Cambios a lo que ya existe

| Archivo | Cambio | Cuándo |
|---|---|---|
| `PLAN.md` | La hoja de ruta pasa a fases 0 a 8. Cambian las decisiones 1 y 2, y la columna "Se resuelve en" de los pendientes | Ahora |
| `docs/superpowers/plans/2026-12-04-fase-1-contrato-garantizado.md` | Una nota de que quedó reemplazado. Se reescribe como plan de la fase 2, para los dos proveedores, y sus tareas y specs sirven de base | Ahora |
| `docs/guias/0.1-entorno-y-contrato.md` | "`google-genai` en la fase 3" pasa a "`anthropic` en la fase 1" | Ahora |
| `src/providers.py`, `src/main.py` | Los comentarios que anuncian Gemini pasan a anunciar Claude | Antes de la guía 0.3, junto con el comentario de costo |
| `requirements.txt` | Sale `google-genai` y entra `anthropic` | Fase 1 |
| `.env.example` | Salen las variables `GEMINI_*` y entran las `ANTHROPIC_*` | Fase 1 |
| `M1P1/.env` | Se agregan `ANTHROPIC_MODEL=claude-haiku-5-5` y `ANTHROPIC_EFFORT=none`, y `LLM_PROVIDER` pasa a `anthropic` (ya no hay ninguna línea suelta) | Fase 1 |
| `evals/runner.py` (esqueleto) | El ejemplo `--provider gemini` pasa a `--provider anthropic` | Fase 5, cuando se escribe |

## 12. Diferencias con la clase

- **La tabla "Diferencias entre proveedores" de M1L1 está desactualizada para Claude.** Dice que
  tiene "soporte limitado" de herramientas y que es "principalmente texto". Hoy Claude tiene
  structured outputs nativo (lo usamos) y tool use maduro.
- **El Router de la lectura hace fallback solo ante `QuotaError`.** El nuestro lo hace ante
  cualquier error de disponibilidad, y explícitamente no ante un refusal, un error de
  configuración o un bug nuestro (§4).
- **La lectura recomienda `temperature` de 0.0 a 0.2 para clasificar** (M1L1 → Sampling,
  temperatura y top-p). Con Haiku 5.5 no se puede, así que la variabilidad se mide con dos
  corridas (D4).
