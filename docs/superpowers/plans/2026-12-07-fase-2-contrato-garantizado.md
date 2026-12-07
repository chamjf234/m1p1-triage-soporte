# Fase 2: contrato garantizado con los dos proveedores. Implementation Plan

> **Para quien ejecute:** este plan se ejecuta en la sesión principal, una tarea por turno y sin
> subagentes, con el ciclo del `CLAUDE.md` de `AI Engineer Henry/`:
>
> 1. Implementar y verificar.
> 2. Explicar con las clases. Antes, leer en Notion la sección que cita cada tarea.
> 3. Escribir la guía en `docs/guias/`.
> 4. Esperar y proponer el commit y el push, juntos.
>
> Los pasos usan checkboxes (`- [ ]`). Todos los comandos se corren desde `M1P1/`, en PowerShell,
> con el `.venv` activado.

**Goal:** que `python -m src.main "<ticket>"` termine siempre de una de dos formas:

- Imprime un JSON que cumple el contrato, con Claude o con NVIDIA.
- Termina sin traceback, con un código de salida que dice qué hacer: 0 (listo), 1 (reintentar
  más tarde), 2 (hay que corregir algo) o 3 (derivar a un humano).

**Architecture:** tres capas, y cada una cubre lo que la anterior no puede.

- **`src/providers.py`** pide structured output en el formato de cada API. Traduce a un
  vocabulario común por qué terminó el modelo (`LLMResult.finish`) y sus errores
  (`ProviderUnavailable`, `ConfigError` y `ProviderError`).
- **`src/triage.py`** (nuevo) valida con Pydantic en modo estricto. Si la respuesta no cumple,
  reintenta diciéndole al modelo qué estuvo mal. Sus errores son `InvalidTicketError`,
  `ContractError` y `ModelRefusal`.
- **`src/main.py`** convierte cada error en un código de salida y escribe los avisos con `logging`
  en stderr. En stdout deja solo el JSON, en ASCII.

**Tech Stack:** el mismo de la fase 1, sin dependencias nuevas:

- Python 3.12.4.
- `anthropic` 2.17.0, que trae `transform_schema()`.
- `openai` 3.63.0 y `pydantic` 2.14.4.
- `python-dotenv` y PyYAML.

Las specs son scripts (`python -m tests.check_*`), sin pytest. La de errores usa `httpx2`, la
librería HTTP que viene con los dos SDK, para armar errores reales del SDK sin llamar a la API.

**Diseño:** [`docs/superpowers/specs/2026-12-06-claude-principal-design.md`](../specs/2026-12-06-claude-principal-design.md),
secciones §3, §4, D3 y §10.

**Costo:**

- **Tareas 2 y 3:** no gastan. Los chequeos reales de la tarea 3 fallan antes de que el modelo
  genere nada.
- **Tarea 1:** 2 llamadas pagas a Haiku 5.5.
- **Tarea 4:** 4 llamadas pagas.

Con el schema, la entrada sube a unos 940 tokens, y cada llamada cuesta ~USD 0,0003. El total da
menos de USD 0,005, con margen para repetir alguna.

---

## Archivos

| Archivo | Tarea | Cambio |
|---|---|---|
| `tests/check_providers.py` (modificar) | 1, 3 | Tarea 1: cubre los dos proveedores, el `schema` y el `finish` (32 casos). Tarea 3: suma la traducción de errores (46) |
| `src/providers.py` (modificar) | 1, 3 | Tarea 1: `finish` y structured output (archivo completo en el step 3). Tarea 3: errores tipados (6 reemplazos) |
| `src/main.py` (modificar) | 1, 4 | Tarea 1: cambio provisorio, que pasa el schema e imprime `finish`. Tarea 4: archivo nuevo |
| `tests/check_schemas.py` (modificar) | 2 | 3 casos del modo estricto (26 casos) |
| `src/schemas.py` (modificar) | 2 | `ConfigDict(strict=True)` |
| `tests/check_triage.py` (crear) | 2 | Spec del reintento con un proveedor falso (26 casos) |
| `src/triage.py` (crear) | 2 | Validación, reintento con el error compacto y errores del contrato |
| `src/prompts.py` (modificar) | 4 | `available_versions()`, para `--prompt` |
| `tests/check_cli.py` (crear) | 4 | Spec de la CLI vista desde afuera (41 casos) |
| `docs/superpowers/specs/2026-12-06-claude-principal-design.md` (modificar) | 1, 3 | D3, §4 y §10 con lo medido |
| `PLAN.md` (modificar) | 1, 2, 4 | Decisión 2, pendientes resueltos y estado de la fase |
| `docs/guias/2.1` a `2.4` (crear) | 1 a 4 | Una guía de replicación por tarea |

## Verificado al escribir este plan (2026-12-06 y 2026-12-07)

El código de las 4 tareas se probó en una copia del proyecto, con keys falsas. Cada spec se
corrió también con un bug metido a propósito (una mutación), para confirmar que lo detecta:

| Spec | Resultado | Con la mutación |
|---|---|---|
| `check_providers`, tarea 1 | 32/32 | Mandar el schema sin `transform_schema`: 30/32 |
| `check_schemas` | 24/26 en modo laxo, 26/26 en estricto | (el modo laxo hace de mutación) |
| `check_triage` | 26/26 | Reintentar con `str(error)`: 21/26. Los 4 casos del orden de las decisiones se sumaron en la revisión de la tarea 2 |
| `check_providers`, tarea 3 | 46/46 | Sacar el 429 de los transitorios: 45/46 |
| `check_cli` | 32/41 con keys falsas | Sin los avisos INFO de los SDK: 31/41 |

En `check_cli` faltan 9 casos que necesitan keys reales:

- Los 8 del camino feliz.
- El del `404`, porque con una key falsa la API responde 401 antes de mirar el modelo.

El camino feliz se probó aparte, con un proveedor falso y por un pipe. Salió exit 0 y una línea
de ASCII puro, y la "ó" y el emoji volvieron intactos al leer el JSON.

Hechos medidos:

- **El schema de Pydantic no entra tal cual en Claude.** Se probó con `count_tokens`, que es
  gratis, el 2026-12-06:
  - Tal cual: `400`, porque la API exige `"additionalProperties": false` en cada objeto.
  - Corregido eso: otro `400`, porque no admite `minimum` ni `maximum` en un número.
  - `minLength` no lo rechazó, aunque la documentación de structured outputs lo lista como no soportado.
  - Pasado por `anthropic.transform_schema()`: aceptado, con 455 tokens contra 22 sin schema.
    `transform_schema` agrega `additionalProperties: false`, pasa los límites a la descripción
    (`"description": "{maximum: 1, minimum: 0}"`) y no modifica el dict que recibe.
- **El modo estricto de Pydantic** rechaza `true` y `"0.9"` en `confidence`, y acepta el entero
  `1`. `model_json_schema()` no cambia.
- **Los dos SDK reintentan los mismos casos** (lo decide `_should_retry`): sin conexión, timeout,
  408, 409, 429 y 5xx. Cada reintento queda en un INFO del logger `anthropic` u `openai`:
  `Retrying request to /v1/messages in 0.4 seconds`.
- **Una key inválida:** Claude responde 401 y NVIDIA 403. Los dos van a `ConfigError`.
- **Un servidor inalcanzable** (`ANTHROPIC_BASE_URL=http://127.0.0.1:9`) termina en
  `ProviderUnavailable` después de los 2 reintentos del SDK, unos 7,5 s.
- **Una variable vacía en el entorno le gana al `.env`:** `load_dotenv` no la pisa.
  `ANTHROPIC_API_KEY=""` termina en `ConfigError` y no en un 401.
- **Cada corrida de la CLI tarda ~7,6 s antes de llamar al modelo.** `import anthropic` carga
  3.709 módulos (~6,1 s, casi todo `anthropic.types`), e `import openai` tarda ~2 s. Por eso
  `check_cli` dura unos 2 minutos. Queda como el hallazgo 8 de la verificación, en `PLAN.md`.
- **El límite de gasto, para la fase 3.** No se midió llamando a la API: sale del código del SDK
  2.17, que tiene clases para el límite de gasto con 429 (`EnforcedSpendLimitReachedError` y
  `ContractSpendLimitReachedError`, subclases de `RateLimitError`) y con 402
  (`LinkedOrganizationSpendLimitReachedError`, subclase de `PaymentRequiredError`).

## Diferencias con la clase (explicarlas al ejecutar)

- **El backoff lo hacen los SDK.** M1L1 (Rate limits y manejo de errores) escribe a mano un bucle
  de reintentos con backoff exponencial. Acá lo hacen los SDK, que reintentan 2 veces en Claude y
  3 en NVIDIA y respetan `Retry-After`. Nuestro código solo traduce el error final.
- **Structured output nativo, no tool calling.** M1L3 (Tool use / function calling) fuerza la
  estructura con una tool. En NVIDIA medimos el mismo resultado con 334 tokens de entrada contra
  762.
- **Códigos de salida, no códigos HTTP.** M1L3 (De la excepción al código de estado HTTP) mapea
  `ConsultaInvalidaError` a 400 y `ContratoInvalidoError` a 502, porque es una API. Esto es una
  CLI, y el equivalente es el código de salida.
- **El reintento manda el error compacto.** La lectura (Reintentos ante parsing fallido) inyecta
  `str(e)`. Nosotros mandamos `campo: mensaje`, como el repo del profe (fila 2 del repaso).
- **Pydantic en modo estricto.** La lectura usa el modo por defecto, que es laxo (fila 1 del
  repaso).
- **El refusal.** La lectura no lo trata. Acá no se reintenta, y la CLI sale con 3.
- **Nombres en inglés.** `InvalidTicketError` y `ContractError` equivalen a
  `ConsultaInvalidaError` y `ContratoInvalidoError`.

## Diferencias con el diseño

- **`transform_schema` en vez de 6 líneas propias.** D3 decía que no usar `messages.parse` costaba
  unas 6 líneas para quitar del schema lo que la API no acepta. `anthropic.transform_schema()`
  ya viene en el SDK instalado: no hay código propio que mantener, y sigue las reglas de la API si
  cambian.
- **`count_tokens` no rechazó `minLength`.** El diseño (D3 y §10) suponía que la API lo rechazaba, y
  la documentación lo lista como no soportado. No cambia el código: `transform_schema` lo pasa a
  la descripción igual. `minimum` y `maximum` sí dan 400, y la API exige
  `additionalProperties: false`.
- **4 tareas en vez de 3.** La CLI (códigos de salida, logging y ASCII) se separa de los errores
  del proveedor, para que cada paso sea chico.
- **El límite de gasto puede llegar como 429.** El diseño lo esperaba como 400 o 402. Hasta la
  fase 3, un 429 sale como `ProviderUnavailable` (exit 1) y un 402 como `ProviderError` (exit 2).
  Ver "Hechos medidos".

## Fuera de alcance

- `OutOfCredit` y el fallback de Claude a NVIDIA: fase 3.
- `data/metrics.jsonl`: fase 4. Hasta entonces, la línea por llamada va a stderr.
- Un límite de largo para el ticket, y devolver un JSON del contrato ante un refusal: fase 7
  (decisión 3).
- Versiones fijas en `requirements.txt`: fase 8.
- Los ~7,6 s de arranque de la CLI: hallazgo 8 de la verificación, en `PLAN.md`.

---

### Task 1: structured output y `finish` en los dos proveedores

**Files:**
- Modify: `tests/check_providers.py` (archivo completo en el step 1)
- Modify: `src/providers.py` (archivo completo en el step 3)
- Modify: `src/main.py` (3 reemplazos, step 7)
- Modify: `docs/superpowers/specs/2026-12-06-claude-principal-design.md`, `PLAN.md`
- Create: `docs/guias/2.1-structured-output.md`

**Notion, antes de explicar:** M1L3 → JSON Schema y modo JSON; Tool use / function calling.

- [ ] **Step 1: Escribir la spec `tests/check_providers.py` (archivo completo)**

```python
"""Especificación ejecutable de src/providers.py, SIN llamar a ninguna API.

Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_providers

¿Cómo se prueba un cliente de una API sin llamarla? Después de crear el proveedor,
reemplazamos su `client` por uno falso que anota lo que recibe y devuelve una respuesta
armada a mano. Así revisamos lo que es NUESTRO (cómo traducimos el pedido y la respuesta)
gratis, rápido y siempre igual. Que la API real conteste se ve en los pasos de
verificación de cada tarea, con llamadas de verdad.

Qué tiene que exponer src/providers.py:
    AnthropicProvider, NvidiaProvider -> clases con un atributo `client` y
                                         complete(messages, schema) -> LLMResult
    LLMResult.finish -> "stop", "length", "refusal" u "other", igual para los dos
"""
import copy
import os
import sys
from types import SimpleNamespace

# Valores falsos: crear los clientes NO llama a ninguna API, así que keys inventadas
# alcanzan. Se fijan ANTES de crear los proveedores, porque los leen en __init__.
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-falsa-para-la-spec"
os.environ["ANTHROPIC_MODEL"] = "claude-haiku-5-5"
os.environ["NVIDIA_API_KEY"] = "nvapi-falsa-para-la-spec"
os.environ["NVIDIA_MODEL"] = "nvidia/modelo-de-prueba"

try:
    from src.providers import AnthropicProvider, NvidiaProvider
except ImportError as error:
    sys.exit(f"Todavía no existe lo que esta spec importa de src/providers.py:\n  {error}")

resultados = []  # lista de (nombre_del_caso, paso_bien: bool)


def check(nombre, ok):
    resultados.append((nombre, bool(ok)))


MENSAJES = [
    {"role": "system", "content": "Sos un asistente de triage."},
    {"role": "user", "content": "<ticket>\nMe cobraron dos veces.\n</ticket>"},
]

# Un JSON Schema chico con lo que la API de Claude no acepta tal cual: un objeto sin
# "additionalProperties": false y un número con minimum y maximum.
SCHEMA = {
    "type": "object",
    "properties": {"confidence": {"type": "number", "minimum": 0, "maximum": 1}},
    "required": ["confidence"],
}
# Copia de lo que le pasamos a complete(), para comprobar, después de llamarlo, que no lo
# modificó: triage.py reusa la misma lista y el mismo schema en cada intento, y en la
# fase 3 se los pasa al otro proveedor.
ORIGINALES = copy.deepcopy((MENSAJES, SCHEMA))


class ClienteFalso:
    """Imita a los dos SDKs: client.messages.create() (anthropic) y
    client.chat.completions.create() (openai). Guarda los argumentos y devuelve `respuesta`."""

    def __init__(self, respuesta):
        self.messages = self  # anthropic: client.messages.create(...)
        self.chat = SimpleNamespace(completions=self)  # openai: client.chat.completions.create(...)
        self.respuesta = respuesta
        self.recibido = None

    def create(self, **kwargs):
        self.recibido = kwargs
        return self.respuesta


def llamar(provider, respuesta):
    """Llama a complete() con un cliente falso que devuelve `respuesta`.
    Devuelve (lo que recibió la API, el LLMResult)."""
    provider.client = ClienteFalso(respuesta)
    resultado = provider.complete(MENSAJES, SCHEMA)
    return provider.client.recibido, resultado


def claude(effort="none"):
    """Un AnthropicProvider con ese ANTHROPIC_EFFORT."""
    os.environ["ANTHROPIC_EFFORT"] = effort
    return AnthropicProvider()


def respuesta_claude(stop_reason="end_turn"):
    """Así responde Claude con el razonamiento prendido: una LISTA de bloques tipados, y el
    primero puede ser de razonamiento (con el texto vacío por defecto)."""
    return SimpleNamespace(
        content=[
            SimpleNamespace(type="thinking", thinking="", signature="firma"),
            SimpleNamespace(type="text", text='{"confidence": 0.9}'),
        ],
        usage=SimpleNamespace(input_tokens=896, output_tokens=120),
        stop_reason=stop_reason,
    )


def respuesta_nvidia(finish_reason="stop", content='{"confidence": 0.9}', con_usage=True):
    """Así responde la API de OpenAI (y la de NVIDIA): una lista de choices."""
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason=finish_reason)],
        usage=SimpleNamespace(prompt_tokens=334, completion_tokens=114) if con_usage else None,
    )


# ---------- Claude: el pedido que armamos ----------
pedido, resultado = llamar(claude("none"), respuesta_claude())
check("claude: el system va en el parámetro system=", pedido.get("system") == "Sos un asistente de triage.")
check(
    "claude: messages lleva solo el mensaje del usuario (la API no acepta el rol system ahí)",
    [m["role"] for m in pedido["messages"]] == ["user"],
)
check("claude: manda max_tokens (es obligatorio en esta API)", isinstance(pedido.get("max_tokens"), int))
check("claude: NO manda temperature (la API responde 400 a cualquier valor)", "temperature" not in pedido)
check("claude: manda el modelo de ANTHROPIC_MODEL", pedido.get("model") == "claude-haiku-5-5")
check("claude: effort none -> thinking disabled", pedido.get("thinking") == {"type": "disabled"})
check("claude: effort none -> output_config sin effort (queda el default)", "effort" not in pedido.get("output_config", {}))

formato = pedido.get("output_config", {}).get("format", {})
enviado = formato.get("schema", {})
confidence = enviado.get("properties", {}).get("confidence", {})
check("claude: pide structured output (output_config.format de tipo json_schema)", formato.get("type") == "json_schema")
check("claude: el schema enviado tiene additionalProperties: false (la API lo exige)", enviado.get("additionalProperties") is False)
check("claude: el schema enviado no tiene minimum ni maximum (la API los rechaza)", confidence.get("type") == "number" and "minimum" not in confidence and "maximum" not in confidence)
check("claude: no modifica los mensajes ni el schema que recibe", (MENSAJES, SCHEMA) == ORIGINALES)

pedido_low, _ = llamar(claude("low"), respuesta_claude())
salida_low = pedido_low.get("output_config", {})
check("claude: effort low -> output_config con effort low, además del format", salida_low.get("effort") == "low" and "format" in salida_low)
check("claude: effort low -> sin thinking (queda el adaptativo por defecto)", "thinking" not in pedido_low)

# ---------- Claude: la respuesta que devolvemos ----------
check("claude: text toma solo los bloques de texto, no el de razonamiento", resultado.text == '{"confidence": 0.9}')
check("claude: provider es 'anthropic'", resultado.provider == "anthropic")
check("claude: tokens de entrada desde usage.input_tokens", resultado.prompt_tokens == 896)
check("claude: tokens de salida desde usage.output_tokens", resultado.completion_tokens == 120)
check("claude: latency_s es un número >= 0", isinstance(resultado.latency_s, float) and resultado.latency_s >= 0)
for stop_reason, esperado in [("end_turn", "stop"), ("max_tokens", "length"), ("refusal", "refusal"), ("pause_turn", "other")]:
    _, r = llamar(claude(), respuesta_claude(stop_reason))
    check(f"claude: stop_reason {stop_reason!r} -> finish {esperado!r}", r.finish == esperado)

# ---------- NVIDIA ----------
pedido, _ = llamar(NvidiaProvider(), respuesta_nvidia())
check(
    "nvidia: pide structured output con response_format, y el schema va entero",
    pedido.get("response_format") == {"type": "json_schema", "json_schema": {"name": "triage", "schema": SCHEMA}},
)
check("nvidia: manda temperature=0 (la respuesta más probable)", pedido.get("temperature") == 0)
check("nvidia: el system va dentro de messages (formato OpenAI)", pedido.get("messages") == MENSAJES)
for finish_reason, esperado in [("stop", "stop"), ("length", "length"), ("content_filter", "refusal"), ("tool_calls", "other")]:
    _, r = llamar(NvidiaProvider(), respuesta_nvidia(finish_reason))
    check(f"nvidia: finish_reason {finish_reason!r} -> finish {esperado!r}", r.finish == esperado)
_, r = llamar(NvidiaProvider(), respuesta_nvidia(content=None, con_usage=False))
check("nvidia: content None -> text '' (sigue siendo un str)", r.text == "")
check("nvidia: sin usage -> tokens None (no 0: no lo sabemos)", r.prompt_tokens is None and r.completion_tokens is None)

# ---------- Configuración incompleta ----------
del os.environ["ANTHROPIC_MODEL"]
try:
    AnthropicProvider()
    check("sin ANTHROPIC_MODEL -> RuntimeError", False)
except RuntimeError:
    check("sin ANTHROPIC_MODEL -> RuntimeError", True)

# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
```

- [ ] **Step 2: Correrla y ver que falla**

Run: `python -m tests.check_providers`

Expected: exit 1, con un traceback que termina en
`TypeError: AnthropicProvider.complete() takes 2 positional arguments but 3 were given`.

- [ ] **Step 3: Escribir `src/providers.py` (archivo completo)**

Cambia lo siguiente:

- `LLMResult` suma `finish`.
- Cada proveedor tiene su tabla `FINISH`.
- `complete()` recibe el `schema`: Claude lo manda en `output_config`, pasado por
  `transform_schema`, y NVIDIA en `response_format`, tal cual.

Los errores siguen como en la fase 1 hasta la tarea 3.

```python
"""Clientes de LLM (M1L1).

Dos proveedores con el MISMO método, complete(messages, schema) -> LLMResult:
- AnthropicProvider (Claude): el principal desde la fase 1.
- NvidiaProvider (NIM, API compatible con OpenAI): el secundario.

`schema` es un JSON Schema (un dict). Cada proveedor lo traduce al structured output de SU
API, y el modelo responde con la forma del schema. No es una garantía: un corte por max_tokens
o un refusal la rompen, y Claude solo lee los límites como texto (ver complete). Validar es
trabajo de triage.py (M1L3).

main.py no sabe cuál está usando: depende de "algo que responde complete()", no de
Anthropic ni de NVIDIA. Eso es la inversión de dependencias (la D de SOLID, M0).
"""
import os
import time
from dataclasses import dataclass

import anthropic
from openai import OpenAI


@dataclass
class LLMResult:
    """Lo que devuelve cualquier proveedor, en un formato común.

    ¿Por qué no devolver directamente la respuesta del SDK? Porque cada SDK la estructura
    distinto (OpenAI: r.choices[0].message.content y r.usage.prompt_tokens; Anthropic:
    una lista de bloques en r.content y r.usage.input_tokens). Traducirla acá, en un solo
    lugar, evita que main.py y metrics.py tengan que conocer los detalles de cada proveedor.
    """

    text: str                      # respuesta cruda del modelo (todavía sin validar)
    # Por qué terminó el modelo, con los MISMOS valores para los dos proveedores (cada SDK
    # usa los suyos): "stop" (terminó normal), "length" (se cortó por max_tokens: el JSON
    # viene truncado), "refusal" (se negó a responder) u "other". triage.py decide con esto.
    finish: str
    provider: str                  # "anthropic", "nvidia"... para el log de métricas
    model: str                     # id exacto del modelo: el costo depende de él
    prompt_tokens: int | None      # tokens de entrada; None si el proveedor no los informó
    completion_tokens: int | None  # tokens de salida (incluye los de razonamiento)
    latency_s: float               # segundos que tardó la llamada


class AnthropicProvider:
    """Claude, con el SDK oficial de Anthropic.

    Las diferencias de esta API con la de OpenAI se resuelven ACÁ adentro, y el resto
    del código no las ve (el patrón adaptador):
    - el system va en un parámetro aparte, no como un mensaje más;
    - max_tokens es obligatorio;
    - la respuesta es una lista de bloques con tipo, y puede empezar con uno de razonamiento;
    - el schema del structured output tiene reglas propias (ver complete).
    """

    name = "anthropic"

    # stop_reason de Claude -> nuestro `finish`. Lo que no está acá (stop_sequence,
    # tool_use, pause_turn...) no debería pasar en este pedido, y queda como "other".
    FINISH = {"end_turn": "stop", "max_tokens": "length", "refusal": "refusal"}

    def __init__(self):
        api_key = os.getenv("ANTHROPIC_API_KEY")
        self.model = os.getenv("ANTHROPIC_MODEL")
        # Mismos valores que NVIDIA_REASONING_EFFORT, así hay un solo modelo mental:
        # none apaga el razonamiento; low, medium y high lo dejan adaptativo con ese
        # nivel de esfuerzo. Por defecto none: para triage en 4 categorías no hay
        # evidencia de que razonar ayude, y cuesta tokens y latencia.
        self.effort = os.getenv("ANTHROPIC_EFFORT", "none")

        # Fallar al construir el cliente, con un mensaje claro, es mejor que recibir un
        # 401 confuso en la primera llamada.
        if not api_key or not self.model:
            raise RuntimeError("Faltan ANTHROPIC_API_KEY o ANTHROPIC_MODEL en .env (ver .env.example)")

        # api_key explícita: sin ella el SDK busca credenciales por su cuenta (la variable
        # de entorno u otros logins). Pasarla deja claro que sale de .env, como en NVIDIA.
        # max_retries: dejamos el default del SDK (2 reintentos con backoff exponencial que
        # respeta Retry-After, para conexión, 408, 409, 429 y 5xx). NVIDIA usa 3 porque su
        # tier gratuito limita seguido; el tier pago de Anthropic no lo necesita.
        # timeout=60: el default del SDK es 10 minutos, demasiado para un ticket.
        self.client = anthropic.Anthropic(api_key=api_key, timeout=60)

    def complete(self, messages: list[dict], schema: dict) -> LLMResult:
        """Envía los mensajes y pide una respuesta que cumpla `schema` (un JSON Schema)."""
        # La API de Claude no acepta el rol "system" dentro de messages: va en system=.
        # build_messages() arma la lista con el formato de OpenAI; la separamos acá.
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        kwargs = {
            "model": self.model,
            "messages": [m for m in messages if m["role"] != "system"],
            # Obligatorio en esta API (en la de OpenAI es opcional). El razonamiento, si
            # está prendido, también gasta de este techo. Medido el 2026-12-06 con el prompt
            # v1 y 3 tickets: 344 a 457 tokens de salida con effort none, y 359 a 446 con
            # low. 1024 deja margen sin regalar: solo se cobra lo que se genera.
            "max_tokens": 1024,
        }
        if system:
            kwargs["system"] = system
        # Sin temperature: el SDK 2.x ya no tiene ese parámetro, y la API (versión
        # 2026-10-21, la que manda el SDK) responde 400 a cualquier valor. La consistencia
        # la buscamos con el prompt y con el structured output.

        # Structured output (M1L3, JSON Schema y modo JSON): Claude genera siguiendo el
        # schema, así que el texto sale con su forma, salvo un corte por max_tokens (finish
        # "length") o un refusal. El schema de Pydantic no entra tal cual. Medido el
        # 2026-12-06 con count_tokens (gratis): la API exige "additionalProperties": false
        # en cada objeto y rechaza minimum y maximum (400). transform_schema, del SDK, arma
        # una copia que cumple: agrega lo primero y pasa los límites (minimum, maximum,
        # minLength) a la descripción de cada campo, así el modelo igual los lee. Que se
        # cumplan lo controla Pydantic en triage.py.
        output_config = {"format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)}}
        if self.effort == "none":
            # En Haiku 5.5: válido solo con effort en high o menos; sin effort en output_config
            # queda medium. En Sonnet 5.5 y Opus 5.5, thinking disabled da 400 (ver PLAN.md).
            kwargs["thinking"] = {"type": "disabled"}
        else:
            output_config["effort"] = self.effort
        kwargs["output_config"] = output_config

        start = time.perf_counter()
        response = self.client.messages.create(**kwargs)
        latency = time.perf_counter() - start

        return LLMResult(
            # Los bloques se leen por TIPO, no por posición: con el razonamiento prendido
            # la respuesta empieza con un bloque "thinking", y content[0].text (como en la
            # lectura, que usaba Haiku 4.5) fallaría.
            text="".join(b.text for b in response.content if b.type == "text"),
            finish=self.FINISH.get(response.stop_reason, "other"),
            provider=self.name,
            model=self.model,
            prompt_tokens=response.usage.input_tokens,
            # Incluye los tokens de razonamiento: se cobran como salida.
            completion_tokens=response.usage.output_tokens,
            latency_s=round(latency, 3),
        )


class NvidiaProvider:
    """NVIDIA NIM. Su API es compatible con OpenAI, así que usamos el SDK de openai
    apuntando a otra base_url (el mismo truco que M1/paso2_modelos.py)."""

    name = "nvidia"
    BASE_URL = "https://integrate.api.nvidia.com/v1"

    # finish_reason de la API de OpenAI -> nuestro `finish`. "content_filter" es el
    # equivalente al refusal de Claude: el proveedor cortó la respuesta por seguridad.
    FINISH = {"stop": "stop", "length": "length", "content_filter": "refusal"}

    def __init__(self):
        api_key = os.getenv("NVIDIA_API_KEY")
        self.model = os.getenv("NVIDIA_MODEL")
        # Nemotron 3.5 "razona" por defecto antes de responder. Medido el 2026-12-03 con
        # el prompt v1: unos 560 tokens de razonamiento oculto contra unos 100 de JSON. Eso
        # multiplica casi por 6 los tokens de salida (el costo total sube unas 3 o 4 veces,
        # porque la entrada no cambia), suma 5 s de latencia y, con max_tokens=600, trunca
        # el JSON (finish_reason="length"). Para triage en 4 categorías lo apagamos ("none").
        # Es configurable porque "con o sin razonamiento" es una comparación que los
        # evals pueden medir (valores: none, low, medium, high).
        self.reasoning_effort = os.getenv("NVIDIA_REASONING_EFFORT", "none")

        # Fallar al construir el cliente, con un mensaje claro, es mejor que recibir un
        # 401 confuso en la primera llamada.
        if not api_key or not self.model:
            raise RuntimeError("Faltan NVIDIA_API_KEY o NVIDIA_MODEL en .env (ver .env.example)")

        # max_retries: el SDK de openai YA trae reintentos con backoff exponencial para
        # errores transitorios (conexión, 408, 429 rate limit, 5xx) y respeta el header
        # Retry-After. Es lo que vimos en M1L1, ya implementado; no lo reescribimos.
        # Subimos de 2 (el default) a 3 porque el tier gratuito de NVIDIA limita seguido.
        # timeout: sin él, una llamada colgada bloquearía la CLI indefinidamente.
        self.client = OpenAI(base_url=self.BASE_URL, api_key=api_key, max_retries=3, timeout=60)

    def complete(self, messages: list[dict], schema: dict) -> LLMResult:
        """Envía los mensajes y pide una respuesta que cumpla `schema` (un JSON Schema)."""
        # perf_counter y no time.time(): es un reloj monotónico pensado para medir
        # duraciones (time.time puede saltar si el sistema ajusta la hora).
        start = time.perf_counter()
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            # temperature=0: en clasificación queremos la respuesta MÁS probable, no
            # variedad (M1L1, sampling). Además hace los evals más reproducibles: la
            # misma entrada da (casi siempre) la misma salida.
            temperature=0,
            # Techo de tokens de salida: controla el costo y corta respuestas que se van
            # por las ramas. Nuestro JSON ocupa ~150 tokens; 600 deja margen sin regalar.
            # Si el modelo se queda corto, el JSON sale truncado (finish="length") y
            # triage.py reintenta pidiendo una respuesta más breve.
            max_tokens=600,
            # Parámetro estándar de la API de OpenAI. Probamos tres formas de apagar el
            # razonamiento y las tres funcionan; elegimos esta porque no depende del
            # chat template de NVIDIA (chat_template_kwargs). Escribir "/no_think" en
            # el prompt NO funcionó en este modelo.
            reasoning_effort=self.reasoning_effort,
            # Structured output (M1L3, JSON Schema y modo JSON): NVIDIA restringe la
            # generación al schema token por token, y acepta el de Pydantic tal cual.
            # Medido el 2026-12-04: con un system prompt que pedía un poema, igual
            # devolvió el JSON del contrato. Alternativas medidas: {"type":
            # "json_object"} solo garantiza JSON válido, no los campos; tool calling
            # también restringe, pero cuesta 762 tokens de entrada contra 334.
            # "strict": True no cambió nada en NVIDIA, así que no lo pasamos.
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "triage", "schema": schema},
            },
        )
        latency = time.perf_counter() - start

        # usage puede venir vacío en algunos proveedores (M1L1): si pusiéramos 0, el
        # costo quedaría registrado en 0 sin ningún aviso. None deja claro "no lo sabemos".
        usage = response.usage
        choice = response.choices[0]
        return LLMResult(
            # content puede ser None (por ejemplo, si el modelo solo "razonó" y se quedó
            # sin tokens). "" mantiene el tipo str y deja que la validación lo rechace.
            text=choice.message.content or "",
            finish=self.FINISH.get(choice.finish_reason, "other"),
            provider=self.name,
            model=self.model,
            prompt_tokens=usage.prompt_tokens if usage else None,
            completion_tokens=usage.completion_tokens if usage else None,
            latency_s=round(latency, 3),
        )
```

- [ ] **Step 4: Correr la spec**

Run: `python -m tests.check_providers`

Expected: 32 líneas `OK` y `32/32 casos OK`, con exit 0.

- [ ] **Step 5: Mutación: sin `transform_schema`, la spec tiene que fallar**

El script mete el bug, corre la spec y deja el archivo como estaba, aunque algo falle:

```powershell
@'
import pathlib, subprocess, sys
p = pathlib.Path("src/providers.py")
original = p.read_bytes()
p.write_bytes(original.replace(b"anthropic.transform_schema(schema)", b"schema", 1))
try:
    subprocess.run([sys.executable, "-m", "tests.check_providers"])
finally:
    p.write_bytes(original)
'@ | python -
```

Expected: `30/32 casos OK`. Fallan "additionalProperties: false" y "no tiene minimum ni maximum".
Después, `python -m tests.check_providers` vuelve a dar `32/32`.

- [ ] **Step 6: Confirmar que el contrato no se tocó**

Run: `python -m tests.check_schemas`

Expected: `23/23 casos OK`. El modo estricto llega en la tarea 2.

- [ ] **Step 7: `src/main.py` provisorio (3 reemplazos)**

`main.py` llama a `complete()` y ahora tiene que pasarle el schema. Es provisorio: en la tarea 4,
`main.py` llama a `triage()`.

1. Los imports:

```python
from src.prompts import build_messages, load_prompt
from src.providers import AnthropicProvider, NvidiaProvider
from src.schemas import TriageResponse
```

2. La llamada, `result = provider.complete(messages)`, pasa a:

```python
    # Provisorio (fase 2, tarea 1): pide el schema del contrato. En la tarea 4, main.py
    # llama a triage(), que además valida y reintenta.
    result = provider.complete(messages, TriageResponse.model_json_schema())
```

3. La línea de stderr suma `finish`:

```python
    print(
        f"[{result.provider}/{result.model}] {result.latency_s}s | "
        f"tokens in={result.prompt_tokens} out={result.completion_tokens} | finish={result.finish}",
        file=sys.stderr,
    )
```

- [ ] **Step 8: Llamada paga con Claude (~USD 0,0003)**

```powershell
python -m src.main "Me cobraron dos veces la suscripción de agosto y necesito la factura corregida para mi contador."
```

Expected:

- **stderr:** `[anthropic/claude-haiku-5-5] <1 a 4>s | tokens in=<~940> out=<300 a 460> | finish=stop`.
  Son 508 tokens de entrada en la fase 1, más ~430 del schema.
- **stdout:** un JSON completo con `"category": "billing"`.

- [ ] **Step 9: NVIDIA sigue andando (gratis)**

```powershell
python -m src.main "Me cobraron dos veces la suscripción de agosto y necesito la factura corregida para mi contador." --provider nvidia
```

Expected:

- **stderr:** `[nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b] ... | tokens in=<~334> ... | finish=stop`.
  El "nvidia/nvidia" se resuelve en las tareas 2 y 4. Los tokens no cambian, porque NVIDIA no le
  muestra el schema al modelo (fila 10 del repaso).
- **stdout:** un JSON con `"category": "billing"`.

- [ ] **Step 10: Prueba del poema con Claude (~USD 0,0003)**

¿Structured output obliga a Claude aunque el system pida otra cosa? En NVIDIA ya se midió que sí
(2026-12-04). El script va en ASCII porque PowerShell 5.1 manda el texto a Python en ASCII.

```powershell
@'
from dotenv import load_dotenv
load_dotenv(".env")
from src.providers import AnthropicProvider
from src.schemas import TriageResponse
mensajes = [
    {"role": "system", "content": "Escribe un poema corto sobre el mar. No escribas nada mas."},
    {"role": "user", "content": "Hola"},
]
r = AnthropicProvider().complete(mensajes, TriageResponse.model_json_schema())
print("finish:", r.finish, "| tokens in:", r.prompt_tokens, "out:", r.completion_tokens)
print(r.text)
try:
    TriageResponse.model_validate_json(r.text)
    print("cumple el contrato")
except Exception as error:
    print("no cumple:", type(error).__name__)
'@ | python -
```

Expected:

- `finish: stop`, y un JSON con las 4 claves aunque `answer` traiga un poema. Structured output
  fuerza la forma, no el contenido.
- Lo más probable es `cumple el contrato`. Si sale `no cumple`, se anota qué campo falló. Ese caso
  es el que cubre la tarea 2.

- [ ] **Step 11: Dejar lo medido en los documentos**

En el diseño (`docs/superpowers/specs/2026-12-06-claude-principal-design.md`):

- **D3:**
  - "No usarlo cuesta unas 6 líneas, que quitan del schema lo que la API no acepta." pasa a: "No
    usarlo no cuesta código propio. `anthropic.transform_schema()`, que trae el SDK instalado,
    arma una copia del schema que la API acepta (fase 2, tarea 1)."
  - El párrafo "Por qué Pydantic se queda…" pasa a decir lo que se midió el 2026-12-06 con
    `count_tokens`:
    - La API exige `"additionalProperties": false` y rechaza `minimum` y `maximum`.
    - `count_tokens` no rechazó `minLength`, aunque la documentación lo lista como no soportado.
    - `transform_schema` pasa esos límites a la descripción de cada campo, así que Claude los lee
      pero no los garantiza.
    - Que `confidence` vaya de 0 a 1 y que `answer` no esté vacío lo hace cumplir Pydantic.
  - Al "Dato medido" se le suma: "Con `transform_schema`, el schema suma ~433 tokens de entrada
    (455 contra 22 en un pedido mínimo, medido con `count_tokens`). Con el prompt v1, la llamada
    real de la fase 2 dio `in=<lo del step 8>`."
- **§10:** la fila "Si la API rechaza o ignora `minimum`, `maximum` y `minLength`" se tacha y pasa
  a "**Resuelto el 2026-12-06 con `count_tokens` (gratis)**". El costo queda en 0.

En `PLAN.md`:

- **Decisión 2, la línea de Claude**, pasa a: "`output_config`, con el schema pasado por
  `anthropic.transform_schema()`. La API exige `additionalProperties: false` y rechaza `minimum`
  y `maximum`. `count_tokens` no rechazó `minLength`, aunque la documentación lo lista como no
  soportado. `transform_schema` agrega lo primero y pasa los límites a la descripción de cada
  campo."
- **Sección "Fase 2":** debajo del costo se suma una línea "Medido:" con los tokens de entrada
  de los steps 8 (Claude) y 9 (NVIDIA).

- [ ] **Step 12: Explicar el paso**

Es el punto 4 del ciclo del `CLAUDE.md`. Se apoya en las secciones de Notion de arriba y en las
diferencias con la clase. Decisiones a defender:

- **Structured output, modo JSON o tool calling (M1L3).** El modo JSON garantiza JSON válido,
  pero no los campos. Structured output restringe la generación al schema. Tool calling también
  restringe, pero en NVIDIA cuesta más del doble de tokens de entrada.
- **`transform_schema`, a mano o `messages.parse`.**
  - Usar lo que ya trae el SDK instalado es el escalón más barato: cero líneas propias.
  - `messages.parse` validaría dentro del SDK de Anthropic, y quedarían dos validaciones
    distintas, una por proveedor (D3).
- **Qué ve cada modelo.** Claude lee el schema: la entrada sube ~430 tokens, y los límites le
  llegan como texto en la descripción. NVIDIA restringe con el schema, pero no se lo muestra al
  modelo.
- **`finish`, un vocabulario común.** Cada SDK nombra distinto por qué terminó el modelo. Traducirlo
  en el adaptador deja que `triage.py` decida sin saber de qué proveedor viene. Lo desconocido
  queda como `"other"`, en vez de romper.
- **Por qué el `schema` es un parámetro de `complete()`.** El contrato es de `triage.py`. El
  proveedor solo lo traduce a su API.
- **Lo que mostró la prueba del poema.** Structured output fuerza la forma, no el contenido.

- [ ] **Step 13: Escribir la guía `docs/guias/2.1-structured-output.md`**

Los comandos se corren desde `M1P1-practica/`. La guía incluye:

- **Orden de construcción:**
  1. Copiar `tests/check_providers.py` de la referencia y verla fallar con el `TypeError`.
  2. `finish` en `LLMResult`, y las dos tablas `FINISH`.
  3. `complete(messages, schema)` en Claude, con `output_config` y `transform_schema`.
  4. Lo mismo en NVIDIA, con `response_format`.
  5. Los 3 cambios de `main.py`.
- **Checkpoints:**
  - Antes de escribir código, ver qué hace `transform_schema`:
    `python -c "import anthropic; print(anthropic.transform_schema({'type': 'object', 'properties': {'confidence': {'type': 'number', 'minimum': 0, 'maximum': 1}}}))"`.
    Muestra `'additionalProperties': False` y `'description': '{minimum: 0, maximum: 1}'`.
  - Después del punto 3, la spec avanza hasta NVIDIA y se corta con
    `TypeError: NvidiaProvider.complete() takes 2 positional arguments but 3 were given`.
  - Después del punto 4: `32/32 casos OK`.
  - Después del punto 5: las dos llamadas de los steps 8 y 9, con `finish=stop`.
- **Comparar con la referencia:** `git diff --no-index ..\M1P1\src\providers.py src\providers.py`.
  No hace falta que los comentarios coincidan. Tienen que coincidir los parámetros que se mandan
  a cada API, que es lo que revisa la spec.
- **Preguntas de control:**
  - Si el proveedor ya fuerza el schema, ¿para qué validar con Pydantic?
  - ¿Por qué la API de Claude rechaza `minimum`, y qué hace `transform_schema` con esa regla?
  - ¿Qué es `finish`, y por qué no usar directamente el `stop_reason` de cada SDK?

- [ ] **Step 14: Esperar y proponer el commit**

Se hace cuando lo apruebes. Este commit lleva también lo que se escribió al planificar: este plan,
el enlace en el plan viejo y la sección "Fase 2" de `PLAN.md`.

```powershell
git add tests/check_providers.py src/providers.py src/main.py PLAN.md docs/superpowers/specs/2026-12-06-claude-principal-design.md docs/superpowers/plans/2026-12-04-fase-1-contrato-garantizado.md docs/superpowers/plans/2026-12-07-fase-2-contrato-garantizado.md docs/guias/2.1-structured-output.md
git commit -m "feat: pedir structured output a los dos proveedores" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push
```

---

### Task 2: validación estricta con reintento (`src/triage.py`)

**Files:**
- Modify: `tests/check_schemas.py` (2 inserciones), `src/schemas.py` (3 reemplazos)
- Create: `tests/check_triage.py`, `src/triage.py`
- Modify: `PLAN.md`
- Create: `docs/guias/2.2-validacion-y-reintento.md`

**Notion, antes de explicar:** M1L3 → Validación con Pydantic; Reintentos ante parsing fallido;
Errores tipados.

- [ ] **Step 1: Sumar 3 casos a `tests/check_schemas.py`**

Debajo de `debe_pasar("confidence en el borde superior (1.0)", con(confidence=1.0))`:

```python
# En JSON, 1 y 1.0 son el mismo número: el modo estricto no debe rechazar el entero.
debe_pasar("confidence entera (1)", con(confidence=1))
```

Debajo de `debe_fallar("confidence como porcentaje (92)", con(confidence=92))`:

```python
# Modo estricto: en el modo por defecto, Pydantic convierte estos dos en 1.0 y 0.9 sin avisar.
debe_fallar("confidence booleana (true)", con(confidence=True))
debe_fallar("confidence como texto ('0.9')", con(confidence="0.9"))
```

- [ ] **Step 2: Ver que el modo laxo deja pasar dos de los tres**

Run: `python -m tests.check_schemas`

Expected: `24/26 casos OK`. Fallan "confidence booleana (true)" y "confidence como texto ('0.9')".

- [ ] **Step 3: Modo estricto en `src/schemas.py` (3 reemplazos)**

1. En el docstring, `- main.py lo usa para validar lo que devuelve el LLM (y reintentar si no cumple).`
   pasa a `- triage.py lo usa para validar lo que devuelve el LLM (y reintentar si no cumple).`
2. `from pydantic import BaseModel, Field` pasa a `from pydantic import BaseModel, ConfigDict, Field`.
3. Debajo del docstring de `TriageResponse`:

```python
    # strict=True: sin conversiones silenciosas de tipo. En el modo por defecto (laxo),
    # Pydantic acepta "confidence": true como 1.0 y "0.9" (un texto) como 0.9. El contrato
    # pasaría aunque el modelo no lo respete, que es justo lo que queremos detectar (fila 1
    # del repaso). El entero 1 sigue pasando: en JSON, 1 y 1.0 son el mismo número.
    model_config = ConfigDict(strict=True)
```

Run: `python -m tests.check_schemas`

Expected: `26/26 casos OK`.

- [ ] **Step 4: Escribir la spec `tests/check_triage.py`**

```python
"""Spec de src/triage.py: valida, reintenta con el error y falla con errores tipados.

No llama a ninguna API: usa un proveedor falso que devuelve respuestas guionadas. Así se
prueba la LÓGICA de reintentos gratis, rápido y siempre igual (un LLM real no falla a pedido).

Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_triage
"""
import logging
import sys

try:
    from src.providers import LLMResult
    from src.schemas import TriageResponse
    from src.triage import MAX_ATTEMPTS, ContractError, InvalidTicketError, ModelRefusal, triage
except ImportError as error:
    sys.exit(f"Todavía no existe lo que esta spec importa:\n  {error}")

# triage.py registra cada intento con logging. Acá esos avisos son esperables, así que los
# apagamos para que el reporte se lea limpio.
logging.disable(logging.CRITICAL)

VALIDA = '{"answer": "Revisamos el doble cobro.", "confidence": 0.9, "category": "billing", "actions": ["Verificar cargos"]}'
MAYUSCULA = VALIDA.replace('"billing"', '"Billing"')  # JSON bien formado que viola el contrato
TRUNCADA = VALIDA[:40]  # JSON roto, como cuando se acaba max_tokens
CUATRO_ERRORES = '{"answer": "", "confidence": 5, "category": "x", "actions": [""]}'  # rompe los 4 campos
PROMPT = {"system": "Clasifica el ticket.", "user": "<ticket>\n{ticket}\n</ticket>"}
TICKET = "me cobraron dos veces"
AVISO = "Tu respuesta anterior"


class FakeProvider:
    """Devuelve las respuestas en orden (la última se repite) y anota lo que recibió.

    Cada respuesta es un texto (el modelo terminó normal: finish="stop") o una tupla
    (texto, finish) para simular un corte por largo o un refusal.
    """

    def __init__(self, *respuestas):
        self.respuestas = respuestas
        self.systems = []  # system prompt de cada llamada, en orden
        self.users = []  # mensaje del usuario de cada llamada
        self.schemas = []  # schema que pidió triage en cada llamada

    def complete(self, messages, schema):
        # Guardamos el string tal como llegó en ESTA llamada: si triage lo cambia después,
        # el registro no se altera (los str de Python son inmutables).
        self.systems.append(messages[0]["content"])
        self.users.append(messages[1]["content"])
        self.schemas.append(schema)
        respuesta = self.respuestas[min(len(self.systems), len(self.respuestas)) - 1]
        texto, finish = respuesta if isinstance(respuesta, tuple) else (respuesta, "stop")
        return LLMResult(text=texto, finish=finish, provider="fake", model="fake",
                         prompt_tokens=1, completion_tokens=1, latency_s=0.0)


resultados = []  # lista de (nombre_del_caso, paso_bien: bool)


def check(nombre, ok):
    resultados.append((nombre, bool(ok)))


def levanta(error_esperado, fake, ticket=TICKET):
    """True si triage() levanta ese error. Cualquier otra excepción NO se atrapa a
    propósito: si aparece, triage está fallando de una forma que main.py no espera."""
    try:
        triage(ticket, fake, PROMPT)
    except error_esperado:
        return True
    return False


# 1. Válida de entrada: una sola llamada, sin aviso y con el schema del contrato.
fake = FakeProvider(VALIDA)
respuesta = triage(TICKET, fake, PROMPT)
check("válida al primer intento -> devuelve la respuesta", respuesta.category == "billing")
check("válida al primer intento -> 1 llamada", len(fake.systems) == 1)
check("válida al primer intento -> sin aviso de error", AVISO not in fake.systems[0])
check("pide el schema generado desde TriageResponse", fake.schemas[0] == TriageResponse.model_json_schema())
check("el ticket llega al modelo", TICKET in fake.users[0])

# 2. Inválida y después válida: reintenta UNA vez, con el error compacto en el system.
fake = FakeProvider(MAYUSCULA, VALIDA)
triage(TICKET, fake, PROMPT)
check("inválida y luego válida -> 2 llamadas", len(fake.systems) == 2)
check("el 2º intento lleva el aviso en el system", AVISO in fake.systems[1])
check("el aviso nombra el campo que falló ('category: ...')", "category:" in fake.systems[1])
check("el aviso no copia la salida del modelo ('Billing')", "Billing" not in fake.systems[1])
check("el aviso no trae la URL de la doc de Pydantic", "errors.pydantic.dev" not in fake.systems[1])
check("el mensaje del usuario no cambia entre intentos", fake.users[0] == fake.users[1])

# 3. Cortada por largo (finish="length"): reintenta pidiendo una respuesta más breve.
fake = FakeProvider((TRUNCADA, "length"), VALIDA)
triage(TICKET, fake, PROMPT)
check("cortada por largo -> reintenta y se recupera", len(fake.systems) == 2)
check("cortada por largo -> el aviso pide una respuesta más breve", "más breve" in fake.systems[1])
check("cortada por largo -> el aviso no trae el error de parseo", "EOF" not in fake.systems[1])

# 4. Siempre inválida: ContractError después de exactamente MAX_ATTEMPTS llamadas.
fake = FakeProvider(MAYUSCULA)
check("siempre inválida -> ContractError", levanta(ContractError, fake))
check(f"siempre inválida -> exactamente {MAX_ATTEMPTS} llamadas", len(fake.systems) == MAX_ATTEMPTS)
check("el aviso no se acumula (1 por system prompt)", fake.systems[-1].count(AVISO) == 1)

# 5. Cuatro errores a la vez: el aviso se queda con los 3 primeros.
fake = FakeProvider(CUATRO_ERRORES, VALIDA)
triage(TICKET, fake, PROMPT)
check("4 errores -> el aviso nombra los 3 primeros campos", all(f"{c}:" in fake.systems[1] for c in ("answer", "confidence", "category")))
check("4 errores -> el aviso no nombra el 4º (actions)", "actions" not in fake.systems[1])

# 6. Refusal: ModelRefusal sin reintentar.
fake = FakeProvider(("", "refusal"))
check("refusal -> ModelRefusal", levanta(ModelRefusal, fake))
check("refusal -> 1 sola llamada, sin reintento", len(fake.systems) == 1)

# 7. Ticket vacío: InvalidTicketError sin gastar ni una llamada.
fake = FakeProvider(VALIDA)
check("ticket vacío -> InvalidTicketError", levanta(InvalidTicketError, fake, ticket="   "))
check("ticket vacío -> 0 llamadas", len(fake.systems) == 0)

# 8. El orden de las decisiones: un refusal gana aunque el texto valide, y lo que valida
#    se usa aunque el modelo no haya terminado con "stop".
fake = FakeProvider((VALIDA, "refusal"))
check("refusal con JSON válido -> igual ModelRefusal", levanta(ModelRefusal, fake))
for finish in ("length", "other"):
    fake = FakeProvider((VALIDA, finish))
    check(f"finish={finish} con JSON válido -> la usa, 1 llamada",
          triage(TICKET, fake, PROMPT).category == "billing" and len(fake.systems) == 1)


# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
```

- [ ] **Step 5: Correrla y ver que falla**

Run: `python -m tests.check_triage`

Expected: exit 1, con

```text
Todavía no existe lo que esta spec importa:
  No module named 'src.triage'
```

- [ ] **Step 6: Escribir `src/triage.py`**

```python
"""Triage con contrato garantizado (M1L3).

Tres capas, y cada una cubre lo que la anterior no puede:
1. Structured output (providers.py): el proveedor restringe la generación al schema.
2. Pydantic en modo estricto (schemas.py): valida igual, porque "forzar la estructura no
   elimina los fallos" (M1L3). Un JSON truncado por max_tokens sigue pasando, y Claude
   recibe los límites (minimum, maximum, minLength) solo como texto en la descripción, no
   como restricción, así que no los garantiza.
3. Reintento con el error (este archivo): si la validación falla, se vuelve a pedir
   diciéndole al modelo QUÉ estuvo mal. Repetir la llamada idéntica es "una apuesta al
   azar" (M1L3): con temperature=0 (NVIDIA) devuelve casi seguro lo mismo.
"""
import logging

from pydantic import ValidationError

from src.prompts import build_messages
from src.schemas import TriageResponse

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3  # 1 intento + 2 reintentos, como max_intentos=3 en M1L3

# El schema se genera desde el modelo Pydantic: "el schema no se escribe dos veces" (M1L3).
# Si mañana TriageResponse gana un campo, los dos proveedores lo piden solos.
SCHEMA = TriageResponse.model_json_schema()


class InvalidTicketError(Exception):
    """El ticket no se puede procesar, así que no se llama al modelo.

    Equivale a ConsultaInvalidaError de M1L3 (HTTP 400). main.py sale con código 2.
    """


class ContractError(Exception):
    """El modelo no cumplió el contrato en MAX_ATTEMPTS intentos.

    Equivale a ContratoInvalidoError de M1L3 (HTTP 502). main.py sale con código 2: es un
    problema del prompt, del schema o de max_tokens (si se cortó: ver finish en el log), y
    reintentar igual no lo arregla.
    """


class ModelRefusal(Exception):
    """El modelo se negó a responder. main.py sale con código 3.

    No se reintenta: insistir (o, en la fase 3, pasarle el ticket a otro proveedor) sería
    saltarse una barrera de seguridad.
    """


def _feedback(error: ValidationError) -> str:
    """El error en formato compacto, "campo: mensaje", con los 3 primeros como mucho.

    No usamos str(error): mide cientos de caracteres, trae la URL de la doc de Pydantic y un
    input_value que copia la salida del modelo (texto no confiable) al system prompt, el rol
    con más autoridad (fila 2 del repaso). Acá solo leemos loc (dónde) y msg (qué). Es seguro
    mientras TriageResponse no use extra="forbid": con eso, loc traería claves inventadas
    por el modelo.
    """
    return "; ".join(
        # loc es la ruta al campo: ("actions", 0) -> "actions.0". Un JSON roto no tiene
        # campo (loc vacío), así que queda solo el mensaje.
        f"{'.'.join(map(str, e['loc']))}: {e['msg']}" if e["loc"] else e["msg"]
        for e in error.errors()[:3]
    )


def triage(ticket: str, provider, prompt: dict) -> TriageResponse:
    """Clasifica un ticket y devuelve una respuesta que cumple el contrato.

    provider: cualquier objeto con complete(messages, schema) -> LLMResult.
    prompt: el dict que devuelve load_prompt(), con las claves "system" y "user".
    """
    # Validar ANTES de llamar: un ticket vacío gastaría tokens en una respuesta inventada.
    if not ticket.strip():
        raise InvalidTicketError("El ticket está vacío.")

    messages = build_messages(prompt, ticket)
    base_system = messages[0]["content"]
    for attempt in range(1, MAX_ATTEMPTS + 1):
        # Los errores del proveedor NO se atrapan acá: su SDK ya reintentó con backoff, y
        # reintentarlos otra vez multiplicaría las llamadas (3 x 3 = 9 con Claude).
        result = provider.complete(messages, SCHEMA)
        # Una línea por llamada al LLM (en la fase 4 pasa a data/metrics.jsonl). Va solo el
        # modelo, sin el proveedor delante: el id de NVIDIA ya empieza con "nvidia/", y se
        # leía "nvidia/nvidia/..." (hallazgo 5 de la verificación).
        log.info(
            "intento %d/%d | %s | %.2fs | tokens in=%s out=%s | finish=%s",
            attempt, MAX_ATTEMPTS, result.model, result.latency_s,
            result.prompt_tokens, result.completion_tokens, result.finish,
        )
        if result.finish == "refusal":
            raise ModelRefusal(f"{result.provider} se negó a responder este ticket.")
        try:
            # model_validate_json convierte en ValidationError tanto el JSON roto como el
            # JSON bien formado que viola el contrato: un solo except cubre los dos casos.
            return TriageResponse.model_validate_json(result.text)
        except ValidationError as error:
            # Python borra la variable "error" al salir del except: guardamos el texto.
            last_error = _feedback(error)
        log.warning("intento %d/%d fuera de contrato: %s", attempt, MAX_ATTEMPTS, last_error)
        if result.finish == "length":
            # El error sería "EOF while parsing", que no le dice al modelo qué hacer: no
            # sabe que se pasó de largo (fila 3 del repaso).
            correction = "Tu respuesta anterior se cortó por superar el largo máximo. Responde más breve."
        else:
            correction = f"Tu respuesta anterior fue inválida: {last_error}. Corrígela."
        # Va al system prompt y no al mensaje del usuario: es una corrección a las
        # instrucciones, no un dato nuevo del cliente (M1L3). Partimos del system original
        # para no acumular los errores de intentos viejos.
        messages[0]["content"] = f"{base_system}\n\n({correction})"
    raise ContractError(f"El modelo no cumplió el contrato en {MAX_ATTEMPTS} intentos. Último error: {last_error}")
```

- [ ] **Step 7: Correr la spec**

Run: `python -m tests.check_triage`

Expected: `26/26 casos OK`, con exit 0.

- [ ] **Step 8: Mutación: reintentar con `str(error)` tiene que fallar**

```powershell
@'
import pathlib, subprocess, sys
p = pathlib.Path("src/triage.py")
original = p.read_bytes()
p.write_bytes(original.replace(b"last_error = _feedback(error)", b"last_error = str(error)", 1))
try:
    subprocess.run([sys.executable, "-m", "tests.check_triage"])
finally:
    p.write_bytes(original)
'@ | python -
```

Expected: `21/26 casos OK`. Fallan los 5 casos del formato del aviso:

- "nombra el campo".
- "no copia la salida".
- "no trae la URL".
- Los dos de "4 errores".

Después, `python -m tests.check_triage` vuelve a dar `26/26`.

- [ ] **Step 9: Las otras specs siguen igual**

Run: `python -m tests.check_providers; python -m tests.check_schemas`

Expected: `32/32` y `26/26`.

- [ ] **Step 10: Actualizar `PLAN.md`**

En "Pendientes del repaso", las filas 1 y 2 pasan a `Resuelto en la fase 2, tarea 2`, y la 3 a
`Resuelto en la fase 2, tareas 1 y 2`.

- [ ] **Step 11: Explicar el paso**

Decisiones a defender:

- **Las tres capas.** Por qué se valida aunque el proveedor fuerce el schema. Hay tres razones:
  - Un JSON cortado por `max_tokens` igual llega.
  - Claude no garantiza los límites, porque le llegan como texto.
  - Cambiar de proveedor no tiene que cambiar las garantías.
- **Modo estricto.** `true` como `1.0` es un error del modelo que el modo laxo esconde. El entero
  `1` pasa porque en JSON es el mismo número.
- **Error compacto, no `str(e)`.** Son menos tokens y menos ruido. Además, `input_value` copiaría
  texto no confiable, la salida del modelo, al rol con más autoridad.
- **La corrección va al system, rearmado desde el original.** Es una instrucción, no un dato del
  cliente (M1L3), y así los errores no se acumulan.
- **`length` y `refusal`.** Un corte por largo necesita otra corrección: "más breve", no "EOF". Un
  refusal no se reintenta, porque insistir sería saltarse una barrera.
- **Los errores del proveedor no se atrapan en `triage`.** Su SDK ya reintentó, y volver a
  reintentar acá daría 3 × 3 = 9 llamadas.

- [ ] **Step 12: Escribir la guía `docs/guias/2.2-validacion-y-reintento.md`**

La guía incluye:

- **Orden de construcción:**
  1. Los 3 casos de `check_schemas` (24/26) y el modo estricto (26/26).
  2. Copiar `check_triage.py` y verla fallar.
  3. En `triage.py`, primero las 3 excepciones, `MAX_ATTEMPTS`, `SCHEMA` y un `triage()` que
     valide el ticket vacío y devuelva el primer intento válido.
  4. Después `_feedback()` y el bucle de reintentos.
- **Checkpoints:**
  - Después del punto 3, la spec pasa el caso 1 y se corta en el caso 2 con un traceback de
    `ValidationError`. Es justo lo que arregla el reintento.
  - Después del punto 4: `26/26`.
  - Para ver la diferencia entre los dos formatos del error (el script va en ASCII, por
    PowerShell 5.1):

    ```powershell
    @'
    from src.schemas import TriageResponse
    from src.triage import _feedback
    try:
        TriageResponse.model_validate_json('{"answer":"","confidence":5,"category":"x","actions":[]}')
    except Exception as e:
        print(len(str(e)), "caracteres con str(e)")
        print(len(_feedback(e)), "caracteres con _feedback(e):", _feedback(e))
    '@ | python -
    ```

    Da unos 630 caracteres con `str(e)` y 172 con `_feedback(e)`, todo en una línea:

    ```text
    answer: String should have at least 1 character; confidence: Input should be less than or equal to 1; category: Input should be 'billing', 'technical', 'account' or 'other'
    ```
- **Comparar:** `git diff --no-index ..\M1P1\src\triage.py src\triage.py`.
- **Preguntas de control:**
  - ¿Por qué el reintento le dice al modelo qué falló, en vez de repetir el pedido?
  - ¿Qué problema de seguridad tiene meter `str(e)` en el system prompt?
  - ¿Por qué un refusal no se reintenta, ni se le pasa a otro proveedor?

- [ ] **Step 13: Esperar y proponer el commit**

```powershell
git add tests/check_schemas.py src/schemas.py tests/check_triage.py src/triage.py PLAN.md docs/guias/2.2-validacion-y-reintento.md
git commit -m "feat: validar en modo estricto y reintentar con el error compacto" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push
```

---

### Task 3: errores del proveedor tipados

**Files:**
- Modify: `tests/check_providers.py` (5 reemplazos), `src/providers.py` (6 reemplazos)
- Modify: `docs/superpowers/specs/2026-12-06-claude-principal-design.md` (§4 y §10)
- Create: `docs/guias/2.3-errores-del-proveedor.md`

**Notion, antes de explicar:** M1L1 → Rate limits y manejo de errores. M1L3 → Errores tipados.
M0L2 → Manejo de excepciones.

- [ ] **Step 1: Sumar los errores a `tests/check_providers.py` (5 reemplazos)**

1. Debajo de `from types import SimpleNamespace`, con una línea en blanco antes:

```python
import anthropic
import httpx2  # la librería HTTP de los dos SDKs: viene instalada con ellos
import openai
```

2. El import de `src.providers` pasa a:

```python
    from src.providers import (
        AnthropicProvider,
        ConfigError,
        NvidiaProvider,
        ProviderError,
        ProviderUnavailable,
    )
```

3. `ClienteFalso` levanta la respuesta si es una excepción. Su docstring termina en
   "…devuelve `respuesta`; si `respuesta` es una excepción, la levanta, como haría el SDK ante un
   error de la API.", y `create` pasa a:

```python
    def create(self, **kwargs):
        self.recibido = kwargs
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        return self.respuesta
```

4. Antes de `# ---------- Configuración incompleta ----------`:

```python
# ---------- Errores del SDK -> errores nuestros (diseño §4) ----------
PEDIDO = httpx2.Request("POST", "https://api.ejemplo.com")


def error_http(clase, status):
    """El error que levanta el SDK cuando la API responde con ese código HTTP."""
    return clase(f"Error code: {status}", response=httpx2.Response(status, request=PEDIDO), body=None)


def error_de(provider, error_sdk):
    """La excepción que sale de complete() cuando el SDK levanta `error_sdk` (o None)."""
    try:
        llamar(provider, error_sdk)
    except Exception as error:
        return error
    return None


for nombre, error_sdk, esperado in [
    ("sin conexión", anthropic.APIConnectionError(request=PEDIDO), ProviderUnavailable),
    ("timeout", anthropic.APITimeoutError(request=PEDIDO), ProviderUnavailable),
    ("429 rate limit", error_http(anthropic.RateLimitError, 429), ProviderUnavailable),
    ("500 error del servidor", error_http(anthropic.InternalServerError, 500), ProviderUnavailable),
    ("529 sobrecargado", error_http(anthropic.OverloadedError, 529), ProviderUnavailable),
    ("401 key inválida", error_http(anthropic.AuthenticationError, 401), ConfigError),
    ("403 sin permiso", error_http(anthropic.PermissionDeniedError, 403), ConfigError),
    ("400 pedido mal armado", error_http(anthropic.BadRequestError, 400), ProviderError),
    ("404 modelo inexistente", error_http(anthropic.NotFoundError, 404), ProviderError),
]:
    check(f"claude: {nombre} -> {esperado.__name__}", type(error_de(claude(), error_sdk)) is esperado)

error = error_de(claude(), error_http(anthropic.RateLimitError, 429))
check("claude: guarda el error del SDK como causa (raise ... from error)", isinstance(error.__cause__, anthropic.RateLimitError))
check("claude: el mensaje dice qué proveedor falló", str(error).startswith("anthropic: "))
# NVIDIA usa la misma traducción, con los errores de SU SDK (openai).
check("nvidia: sin conexión -> ProviderUnavailable", type(error_de(NvidiaProvider(), openai.APIConnectionError(request=PEDIDO))) is ProviderUnavailable)
check("nvidia: 401 key inválida -> ConfigError", type(error_de(NvidiaProvider(), error_http(openai.AuthenticationError, 401))) is ConfigError)

```

5. El bloque "Configuración incompleta" pasa a cubrir los dos proveedores:

```python
# ---------- Configuración incompleta ----------
for clase, variable in [(AnthropicProvider, "ANTHROPIC_MODEL"), (NvidiaProvider, "NVIDIA_MODEL")]:
    del os.environ[variable]
    try:
        clase()
        check(f"{clase.name}: sin {variable} -> ConfigError", False)
    except ConfigError:
        check(f"{clase.name}: sin {variable} -> ConfigError", True)
```

- [ ] **Step 2: Correrla y ver que falla**

Run: `python -m tests.check_providers`

Expected: exit 1, con

```text
Todavía no existe lo que esta spec importa de src/providers.py:
  cannot import name 'ConfigError' from 'src.providers' (...)
```

- [ ] **Step 3: Errores tipados en `src/providers.py` (6 reemplazos)**

1. Los imports suman `import openai` entre `import anthropic` y `from openai import OpenAI`.
2. Entre los imports y `@dataclass`:

```python
class ProviderUnavailable(Exception):
    """El proveedor no puede atender AHORA: sin conexión, timeout, 408, 409, 429 o 5xx, y
    su SDK ya reintentó con backoff. Es transitorio: más tarde puede andar, y en la fase 3
    se prueba el siguiente proveedor. main.py sale con código 1."""


class ConfigError(Exception):
    """Falta configuración en .env, o la API rechazó la key (401 o 403). Hay que corregir
    algo: ni reintentar ni cambiar de proveedor lo arregla. main.py sale con código 2."""


class ProviderError(Exception):
    """La API rechazó el pedido (400, 404, 413, 422...): la request está mal armada, o sea,
    es un bug nuestro, y otro proveedor tampoco lo arreglaría. main.py sale con código 2."""


def _translate(error: Exception, provider: str) -> Exception:
    """Traduce un error de cualquiera de los dos SDKs a uno nuestro (diseño §4).

    Sirve para los dos porque comparten la forma: un error HTTP trae status_code, y uno de
    conexión o de timeout no trae ninguno. Así main.py atrapa nuestras 3 clases y no
    depende de anthropic ni de openai.
    """
    status = getattr(error, "status_code", None)
    message = f"{provider}: {error}"
    # Son los mismos casos que reintentan los dos SDKs: si el error llegó hasta acá, el SDK
    # ya se rindió.
    if status is None or status in (408, 409, 429) or status >= 500:
        return ProviderUnavailable(message)
    if status in (401, 403):
        return ConfigError(message)
    return ProviderError(message)
```

3. En `AnthropicProvider.__init__`, `raise RuntimeError(` pasa a `raise ConfigError(`, con el
   mismo mensaje.
4. En `AnthropicProvider.complete`, `response = self.client.messages.create(**kwargs)` pasa a:

```python
        try:
            response = self.client.messages.create(**kwargs)
        except anthropic.APIError as error:
            # "from error" guarda el error del SDK como causa (__cause__): si alguien
            # imprime el traceback, ve los dos.
            raise _translate(error, self.name) from error
```

5. En `NvidiaProvider.__init__`, `raise RuntimeError(` pasa a `raise ConfigError(`.
6. En `NvidiaProvider.complete`, toda la llamada queda dentro del `try`, con sus comentarios una
   sangría más adentro:

```python
        start = time.perf_counter()
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                # temperature=0: en clasificación queremos la respuesta MÁS probable, no
                # variedad (M1L1, sampling). Además hace los evals más reproducibles: la
                # misma entrada da (casi siempre) la misma salida.
                temperature=0,
                # Techo de tokens de salida: controla el costo y corta respuestas que se van
                # por las ramas. Nuestro JSON ocupa ~150 tokens; 600 deja margen sin regalar.
                # Si el modelo se queda corto, el JSON sale truncado (finish="length") y
                # triage.py reintenta pidiendo una respuesta más breve.
                max_tokens=600,
                # Parámetro estándar de la API de OpenAI. Probamos tres formas de apagar el
                # razonamiento y las tres funcionan; elegimos esta porque no depende del
                # chat template de NVIDIA (chat_template_kwargs). Escribir "/no_think" en
                # el prompt NO funcionó en este modelo.
                reasoning_effort=self.reasoning_effort,
                # Structured output (M1L3, JSON Schema y modo JSON): NVIDIA restringe la
                # generación al schema token por token, y acepta el de Pydantic tal cual.
                # Medido el 2026-12-04: con un system prompt que pedía un poema, igual
                # devolvió el JSON del contrato. Alternativas medidas: {"type":
                # "json_object"} solo garantiza JSON válido, no los campos; tool calling
                # también restringe, pero cuesta 762 tokens de entrada contra 334.
                # "strict": True no cambió nada en NVIDIA, así que no lo pasamos.
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "triage", "schema": schema},
                },
            )
        except openai.APIError as error:
            # Igual que en Claude: la misma traducción, con los errores del SDK de openai.
            raise _translate(error, self.name) from error
        latency = time.perf_counter() - start
```

- [ ] **Step 4: Correr la spec**

Run: `python -m tests.check_providers`

Expected: `46/46 casos OK`.

- [ ] **Step 5: Mutación: sin el 429 en los transitorios, la spec tiene que fallar**

```powershell
@'
import pathlib, subprocess, sys
p = pathlib.Path("src/providers.py")
original = p.read_bytes()
p.write_bytes(original.replace(b"status in (408, 409, 429)", b"status in (408, 409)", 1))
try:
    subprocess.run([sys.executable, "-m", "tests.check_providers"])
finally:
    p.write_bytes(original)
'@ | python -
```

Expected: `45/46 casos OK`. Falla "claude: 429 rate limit -> ProviderUnavailable". Después,
`python -m tests.check_providers` vuelve a dar `46/46`.

- [ ] **Step 6: Los errores reales, gratis**

`main.py` todavía no atrapa nada, así que cada caso termina en un traceback, y eso es lo
esperado. Hay que mirar la última línea: muestra nuestra clase, y arriba, después de "The above
exception was the direct cause of the following exception", el error del SDK. Cada comando deja
la variable como estaba.

```powershell
$env:ANTHROPIC_API_KEY = "sk-ant-falsa"; python -m src.main "hola"; Remove-Item Env:ANTHROPIC_API_KEY
```

Expected: `src.providers.ConfigError: anthropic: 401 invalid x-api-key (...)`.

```powershell
$env:ANTHROPIC_MODEL = "claude-no-existe"; python -m src.main "hola"; Remove-Item Env:ANTHROPIC_MODEL
```

Expected: `src.providers.ProviderError: anthropic: 404 ...`.

```powershell
$env:ANTHROPIC_BASE_URL = "http://127.0.0.1:9"; python -m src.main "hola"; Remove-Item Env:ANTHROPIC_BASE_URL
```

Expected:

- Tarda unos 15 s: ~7,6 s de importar los SDK y ~7,5 s de los 2 reintentos.
- Termina en `src.providers.ProviderUnavailable: anthropic: Connection to 127.0.0.1:9 failed: ...`.
- Los avisos de reintento todavía no se ven: el logging se configura en la tarea 4.

```powershell
$env:NVIDIA_API_KEY = "nvapi-falsa"; python -m src.main "hola" --provider nvidia; Remove-Item Env:NVIDIA_API_KEY
```

Expected: `src.providers.ConfigError: nvidia: Error code: 403`. NVIDIA responde 403, no 401.

- [ ] **Step 7: Dejar en el diseño lo que es para la fase 3**

- **§10:** a la fila "El `error.type` cuando se acaba el crédito" se le suma: "**Visto en el
  código del SDK 2.17 (2026-12-07):** hay clases para el límite de gasto con 429
  (`EnforcedSpendLimitReachedError` y `ContractSpendLimitReachedError`, subclases de
  `RateLimitError`) y con 402 (`LinkedOrganizationSpendLimitReachedError`, subclase de
  `PaymentRequiredError`). Hasta la fase 3, el 429 sale como `ProviderUnavailable` (exit 1) y
  el 402 como `ProviderError` (exit 2)."
- **§4:** a "El límite de gasto devuelve 400, el mismo código que un bug nuestro." se le suma:
  "El SDK 2.17 trae además clases de límite de gasto con 429 y con 402 (ver §10)."

- [ ] **Step 8: Explicar el paso**

Decisiones a defender:

- **Traducir los errores del SDK a clases propias.** Es el mismo adaptador que en las respuestas:
  `main.py`, y en la fase 3 el fallback, deciden con 3 clases nuestras, no con las de cada SDK.
- **Transitorio contra permanente.** El criterio es el mismo conjunto que reintenta el SDK.
  `ProviderUnavailable` quiere decir "el SDK ya reintentó y se rindió". Un 401 no mejora
  esperando.
- **401 y 403 son `ConfigError`, el resto de los 4xx son `ProviderError`.** En los dos hay que
  corregir algo, pero en lugares distintos: el `.env` en un caso, el código en el otro.
- **`raise ... from error`.** Encadena el error del SDK como `__cause__`: el traceback muestra los
  dos, y no se pierde el detalle original.
- **Atrapar `APIError`, no `Exception`.** Un bug nuestro, como un `KeyError`, tiene que seguir
  terminando en traceback.
- **Lo que falta.** El límite de gasto puede llegar como 429, y hasta la fase 3 se confunde con
  un transitorio.

- [ ] **Step 9: Escribir la guía `docs/guias/2.3-errores-del-proveedor.md`**

La guía incluye:

- **Orden de construcción:**
  1. Los 5 cambios de la spec, y verla fallar.
  2. Las 3 clases, `_translate()` y `ConfigError` en los dos `__init__`.
  3. Los dos `try/except`.
- **Checkpoints:**
  - Después del punto 2: `33/46`. Fallan los 13 casos de errores, porque todavía salen los del
    SDK sin traducir.
  - Después del punto 3: `46/46`.
  - Los 4 comandos del step 6.
- **Comparar:** `git diff --no-index ..\M1P1\src\providers.py src\providers.py`.
- **Preguntas de control:**
  - ¿Por qué traducir los errores del SDK a clases propias, en vez de atraparlos en `main.py`?
  - ¿Qué errores son transitorios, y quién los reintenta?
  - ¿Qué agrega `raise ... from error` al traceback?

- [ ] **Step 10: Esperar y proponer el commit**

```powershell
git add tests/check_providers.py src/providers.py docs/superpowers/specs/2026-12-06-claude-principal-design.md docs/guias/2.3-errores-del-proveedor.md
git commit -m "feat: traducir los errores de los SDK a errores propios" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push
```

---

### Task 4: CLI robusta: códigos de salida, logging y JSON en ASCII

**Files:**
- Create: `tests/check_cli.py`
- Modify: `src/prompts.py` (2 reemplazos)
- Modify: `src/main.py` (archivo completo en el step 4)
- Modify: `PLAN.md`
- Create: `docs/guias/2.4-cli-robusta.md`

**Notion, antes de explicar:** M1L3 → De la excepción al código de estado HTTP. M0L2 → Logging.

- [ ] **Step 1: Escribir la spec `tests/check_cli.py`**

```python
"""Spec de la CLI (src/main.py) vista desde afuera, como la usaría otro programa.

Corre la CLI en un subproceso y revisa lo que ve quien la llama: código de salida, stdout
y stderr. Cuesta una llamada paga a Claude por corrida (~USD 0,0003, el camino feliz). El
resto es gratis: NVIDIA no cobra, y la key falsa, el modelo inexistente y el servidor
inalcanzable fallan antes de que el modelo genere nada.

Tarda unos 2 minutos: cada corrida de la CLI paga ~7,6 s de importar los dos SDK.

Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_cli
"""
import logging
import os
import subprocess
import sys

from pydantic import ValidationError

from src.providers import LLMResult
from src.schemas import TriageResponse

# Entorno "real": sin PYTHONIOENCODING ni PYTHONUTF8. Algunas terminales (y las
# herramientas de Claude) los traen puestos y esconden el problema de codificación de
# Windows (hallazgo 1 de la verificación).
ENV_BASE = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}

resultados = []  # lista de (nombre_del_caso, paso_bien: bool)


def check(nombre, ok, detalle=b""):
    resultados.append((nombre if ok else f"{nombre}  -> {detalle[-300:]!r}", bool(ok)))


def run(*args, **env):
    """Corre la CLI con estos argumentos y variables de entorno extra; devuelve bytes crudos."""
    return subprocess.run(
        [sys.executable, "-m", "src.main", *args],
        env={**ENV_BASE, **env},
        capture_output=True,
        timeout=180,
    )


def falla_limpio(nombre, r, codigo, motivo):
    """Un error esperado: el código de salida justo, stdout vacío, nada de traceback, y el
    motivo esperado en stderr.

    El motivo importa porque varios errores comparten el código 2: sin él, un caso podría
    pasar por OTRO camino. Pasó al escribir esta spec: con una key inválida, "modelo
    inexistente" salía con 2, pero por el 401 y no por el 404 que quería probar.
    """
    check(f"{nombre} -> exit {codigo}", r.returncode == codigo, r.stderr)
    check(f"{nombre} -> stdout vacío", r.stdout == b"", r.stdout)
    check(f"{nombre} -> sin traceback", b"Traceback" not in r.stderr, r.stderr)
    check(f"{nombre} -> stderr dice {motivo.decode()!r}", motivo in r.stderr, r.stderr)


# 1. Camino feliz con cada proveedor. El ticket lleva tildes y un emoji a propósito.
for provider in ("anthropic", "nvidia"):
    r = run("Me cobraron dos veces la suscripción 😡", "--provider", provider)
    check(f"{provider} -> exit 0", r.returncode == 0, r.stderr)
    check(f"{provider} -> stdout es ASCII puro", r.stdout.isascii(), r.stdout)
    check(f"{provider} -> una sola línea", r.stdout.count(b"\n") == 1, r.stdout)
    try:
        TriageResponse.model_validate_json(r.stdout)
        check(f"{provider} -> cumple el contrato", True)
    except ValidationError as error:
        check(f"{provider} -> cumple el contrato", False, str(error).encode())
    check(f"{provider} -> stderr registra la llamada", b"tokens in=" in r.stderr, r.stderr)
check("nvidia -> stderr sin 'nvidia/nvidia/'", b"nvidia/nvidia/" not in r.stderr, r.stderr)

# 2. Errores que se detectan ANTES de llamar al modelo -> exit 2. Los motivos van en ASCII:
#    en Windows, stderr hacia un pipe sale en cp1252, y "vacío" no sería b"vac\xc3\xado".
falla_limpio("ticket vacío", run("   "), 2, b"ticket")
falla_limpio("--prompt inexistente", run("hola", "--prompt", "v9"), 2, b"v9")
falla_limpio("LLM_PROVIDER inválido", run("hola", LLM_PROVIDER="foo"), 2, b"LLM_PROVIDER")
# load_dotenv no pisa variables que ya existen, así que la key vacía le gana al .env.
falla_limpio(
    "sin ANTHROPIC_API_KEY", run("hola", "--provider", "anthropic", ANTHROPIC_API_KEY=""), 2, b"Faltan ANTHROPIC_API_KEY"
)

# 3. Errores de la API, sin costo: fallan antes de que el modelo genere nada.
falla_limpio("key inválida", run("hola", "--provider", "anthropic", ANTHROPIC_API_KEY="sk-ant-falsa"), 2, b"401")
falla_limpio("modelo inexistente", run("hola", "--provider", "anthropic", ANTHROPIC_MODEL="claude-no-existe"), 2, b"404")
# En 127.0.0.1:9 no escucha nadie. El SDK reintenta 2 veces con backoff (~8 s en Windows) y
# se rinde. Su aviso de reintento en stderr prueba dos cosas: que reintentó, y que el
# logging de main.py deja ver los avisos INFO del SDK.
falla_limpio(
    "proveedor inalcanzable",
    run("hola", "--provider", "anthropic", ANTHROPIC_BASE_URL="http://127.0.0.1:9"),
    1,
    b"Retrying request",
)

# 4. Lo que no se puede provocar de verdad: un refusal y un contrato incumplido 3 veces.
#    Corremos main() en este mismo proceso con un proveedor falso en el registro. main.py
#    no se entera, porque solo usa complete() (inversión de dependencias, M0L1).
# Acá y no arriba: al importarse, src.main carga el .env en ESTE proceso. Si pasara antes de
# armar ENV_BASE, los subprocesos heredarían las keys, y no notaríamos un main.py que no
# encuentra su .env.
import src.main as cli

logging.disable(logging.CRITICAL)  # los log.error de main() ensuciarían el reporte


def codigo_con(texto, finish):
    """Código de salida de main() si el modelo responde siempre `texto`, con ese finish."""

    class ProveedorFalso:
        def complete(self, messages, schema):
            return LLMResult(text=texto, finish=finish, provider="falso", model="falso",
                             prompt_tokens=0, completion_tokens=0, latency_s=0.0)

    cli.PROVIDERS["falso"] = ProveedorFalso
    sys.argv = ["src.main", "hola", "--provider", "falso"]
    return cli.main()


check("refusal -> exit 3", codigo_con("", "refusal") == 3)
check("contrato incumplido 3 veces -> exit 2", codigo_con('{"category": "Billing"}', "stop") == 2)


# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
```

- [ ] **Step 2: Correrla contra el `main.py` provisorio (1 llamada paga)**

Run: `python -m tests.check_cli`

Expected: exit 1, entre `18/41` y `24/41`. El camino feliz depende de si el texto del modelo trae
tildes. Fallan:

- Los códigos de salida: sale 1 en vez de 2.
- Los tracebacks.
- "LLM_PROVIDER", porque termina en un `KeyError`.
- "Retrying request", porque no hay logging.
- "nvidia/nvidia/".
- El refusal y el contrato, porque `main()` devuelve `None`.

Entre las líneas del reporte aparecen dos salidas sueltas de la sección 4: el `main()` provisorio
imprime lo que le da el proveedor falso.

- [ ] **Step 3: `available_versions()` en `src/prompts.py` (2 reemplazos)**

1. Antes de `def load_prompt`:

```python
def available_versions() -> list[str]:
    """Versiones de prompt disponibles: los nombres de prompts/*.yaml, sin extensión."""
    return sorted(p.stem for p in PROMPTS_DIR.glob("*.yaml"))
```

2. En `load_prompt`, las dos líneas del `if not path.exists():` pasan a una:

```python
        raise FileNotFoundError(f"No existe el prompt '{version}'. Disponibles: {available_versions()}")
```

- [ ] **Step 4: Escribir `src/main.py` (archivo completo)**

```python
"""CLI de triage: recibe un ticket en texto libre e imprime el JSON del contrato.

Uso (desde la carpeta M1P1, con el .venv activado):
    python -m src.main "me cobraron dos veces la suscripción"
    python -m src.main "no puedo entrar" --prompt v1 --provider nvidia

stdout lleva SOLO el JSON, para que otro programa lo consuma con un pipe. Todo lo demás
(una línea por llamada al modelo, reintentos y errores) va a stderr, con logging.

Códigos de salida (diseño §4; la versión CLI de los códigos HTTP de M1L3):
    0  OK: el JSON del contrato está en stdout.
    1  El proveedor no estuvo disponible (caído, saturado o sin conexión): reintentar
       más tarde.
    2  Hay que corregir algo (el ticket, la configuración, el código o el prompt):
       reintentar igual no sirve.
    3  El modelo se negó a responder: derivar el ticket a un humano.

Pendiente:
    fase 3 -> fallback de Claude a NVIDIA
    fase 4 -> registrar métricas en data/metrics.jsonl
    fase 7 -> guardrails de entrada y salida
"""
import argparse
import json
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from src.prompts import available_versions, load_prompt
from src.providers import AnthropicProvider, ConfigError, NvidiaProvider, ProviderError, ProviderUnavailable
from src.triage import ContractError, InvalidTicketError, ModelRefusal, triage

# Cargamos .env con ruta EXPLÍCITA (M1P1/.env). Sin ruta, load_dotenv() la busca
# a partir del archivo que la llama y en algunos contextos falla (lo vimos al probar
# desde stdin). Se hace a nivel de módulo, antes de leer LLM_PROVIDER más abajo.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

log = logging.getLogger(__name__)

# Registro de proveedores: nombre en la CLI -> clase. Sumar Claude en la fase 1 fue
# una línea acá: el resto de main.py no cambió, porque solo usa complete().
PROVIDERS = {
    "anthropic": AnthropicProvider,
    "nvidia": NvidiaProvider,
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Triage de tickets de soporte de Nubbix.")
    parser.add_argument("ticket", help="Texto del ticket, entre comillas.")
    parser.add_argument(
        "--prompt",
        default="v1",
        choices=available_versions(),  # --prompt v9 -> error de uso claro, sin traceback
        help="Versión de prompts/<version>.yaml (default: v1).",
    )
    parser.add_argument(
        "--provider",
        choices=PROVIDERS,  # argparse rechaza solo cualquier valor que no esté en el dict
        # Claude es el principal (fase 1); LLM_PROVIDER en .env puede cambiarlo.
        default=os.getenv("LLM_PROVIDER", "anthropic"),
        help="Proveedor de LLM (default: LLM_PROVIDER en .env).",
    )
    args = parser.parse_args()
    # argparse valida choices solo en lo que llega por la línea de comandos, NO en el
    # default: un LLM_PROVIDER=foo en .env terminaba en KeyError (hallazgo 2 de la
    # verificación). parser.error imprime el uso y sale con 2, como cualquier error de uso.
    if args.provider not in PROVIDERS:
        parser.error(f"LLM_PROVIDER={args.provider!r} no es válido; opciones: {', '.join(PROVIDERS)}")
    return args


def main() -> int:
    # WARNING para todo, e INFO solo para lo nuestro ("src") y para los dos SDKs. Así se
    # ven nuestra línea por llamada y los reintentos del SDK ("Retrying request to ... in
    # 0.45 seconds"), pero no el "HTTP Request: POST ..." que la librería HTTP escribe en
    # cada llamada (M0L2, Logging: los niveles filtran qué se ve).
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    for name in ("src", "anthropic", "openai"):
        logging.getLogger(name).setLevel(logging.INFO)

    args = parse_args()
    # Cada error tipado sale con su código (tabla en el docstring). Un error que no está
    # acá es un bug, y conviene que termine con traceback: es lo que hay que mirar.
    try:
        provider = PROVIDERS[args.provider]()
        response = triage(args.ticket, provider, load_prompt(args.prompt))
    except ProviderUnavailable as error:
        log.error("%s", error)
        return 1
    except ModelRefusal as error:
        log.error("%s", error)
        return 3
    except (InvalidTicketError, ConfigError, ProviderError, ContractError) as error:
        log.error("%s", error)
        return 2

    # Imprimimos el modelo YA VALIDADO, no el texto crudo del LLM: sale siempre en una
    # línea, con las claves en el mismo orden y sin campos extra.
    # ensure_ascii=True es el default de json.dumps; lo escribimos para que nadie lo
    # "limpie". "ó" sale como ó: en Windows, stdout hacia un pipe o un archivo usa
    # cp1252, y las tildes llegaban corruptas y un emoji tiraba la CLI (hallazgo 1 de la
    # verificación). ASCII puro sobrevive a cualquier codificación, y cualquier lector de
    # JSON convierte ó de vuelta en "ó". (model_dump_json() de Pydantic NO escapa.)
    print(json.dumps(response.model_dump(), ensure_ascii=True))
    return 0


# sys.exit(main()): el número que devuelve main() pasa a ser el código de salida del
# proceso, que es lo que lee otro programa (o el runner de evals) para saber qué pasó.
if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 5: Correr la spec (1 llamada paga, ~2 minutos)**

Run: `python -m tests.check_cli`

Expected: `41/41 casos OK`, con exit 0.

- [ ] **Step 6: Mutación: sin los avisos de los SDK, la spec tiene que fallar (1 llamada paga)**

```powershell
@'
import pathlib, subprocess, sys
p = pathlib.Path("src/main.py")
original = p.read_bytes()
p.write_bytes(original.replace(b'for name in ("src", "anthropic", "openai"):', b'for name in ("src",):', 1))
try:
    subprocess.run([sys.executable, "-m", "tests.check_cli"])
finally:
    p.write_bytes(original)
print("restaurado:", p.read_bytes() == original)
'@ | python -
```

Expected: `40/41 casos OK`. Falla "proveedor inalcanzable -> stderr dice 'Retrying request'".
Al final aparece `restaurado: True`.

- [ ] **Step 7: Demo a mano**

El JSON pasa por un pipe de PowerShell y llega intacto (1 llamada paga):

```powershell
python -m src.main "Me cobraron dos veces la suscripción 😡" | python -c "import sys, json; r = json.load(sys.stdin); print(r['category'], r['confidence'])"
```

Expected: `billing 0.9` (o la confianza que dé), y en stderr
`INFO intento 1/3 | claude-haiku-5-5 | ...s | tokens in=... out=... | finish=stop`.

Los códigos de salida, gratis:

```powershell
python -m src.main "   "; $LASTEXITCODE
```

Expected: `ERROR El ticket está vacío.` y `2`.

```powershell
$env:ANTHROPIC_BASE_URL = "http://127.0.0.1:9"; python -m src.main "hola"; $LASTEXITCODE; Remove-Item Env:ANTHROPIC_BASE_URL
```

Expected: dos líneas `INFO Retrying request to /v1/messages in ... seconds`, después
`ERROR anthropic: Connection to 127.0.0.1:9 failed: ...` y `1`.

- [ ] **Step 8: Todas las specs**

Run: `python -m tests.check_schemas; python -m tests.check_providers; python -m tests.check_triage`

Expected: `26/26`, `46/46` y `26/26`. `check_cli` ya dio `41/41` en el step 5.

- [ ] **Step 9: Actualizar `PLAN.md`**

- En la tabla de fases, la fase 2 pasa a `**Hecha** (AAAA-MM-DD)`.
- En "Pendientes de la verificación", los hallazgos 1, 2, 3 y 5 pasan a resueltos, con las
  tareas que figuran en su fila. Por ejemplo, el 3 queda así:
  `Resuelto en la fase 2, tareas 3 y 4`.
- En "Pendientes del repaso", la fila 8 pasa a `Resuelto en la fase 2, tareas 3 y 4`.

- [ ] **Step 10: Explicar el paso**

Decisiones a defender:

- **Códigos de salida.** Son el "código HTTP" de una CLI (M1L3). Cada número le dice a quien
  llama qué hacer: 1 es esperar, 2 es corregir y 3 es derivar. Los errores de argparse ya salen
  con 2, y quedan alineados.
- **`logging` en vez de `print` a stderr (M0L2).** Los niveles filtran qué se ve, y los SDK ya
  usan `logging`. Por eso subir sus loggers a INFO deja ver los reintentos sin escribir nada.
- **ASCII y no UTF-8.**
  - `sys.stdout.reconfigure(encoding="utf-8")` también arregla Windows, pero obliga a quien lee
    a decodificar UTF-8.
  - Los escapes `ó` funcionan con cualquier lector de JSON.
- **`parser.error` para `LLM_PROVIDER`.** argparse no valida el default contra `choices`.
- **`main() -> int` y `sys.exit(main())`.** Por eso la spec puede llamar a `main()` sin que el
  proceso termine.
- **Cómo se prueba una CLI:**
  - Desde afuera, con un subproceso por caso.
  - Con el motivo en stderr, porque un test que pasa por el camino equivocado es peor que
    ninguno.
  - En el mismo proceso, con un proveedor falso, lo que no se puede provocar de verdad.
- **Los ~7,6 s de arranque.** Son el costo de importar los SDK, y quedan como el hallazgo 8 de la
  verificación.

- [ ] **Step 11: Escribir la guía `docs/guias/2.4-cli-robusta.md`**

La guía incluye:

- **Orden de construcción:**
  1. Copiar `check_cli.py` y correrla contra tu `main.py` provisorio. Cuesta 1 llamada.
  2. `available_versions()`.
  3. En `main.py`, en este orden:
     1. `parse_args()`, con `choices` y `parser.error`.
     2. El logging.
     3. El `try/except` con los códigos.
     4. El `print` con `ensure_ascii`.
     5. `sys.exit(main())`.
- **Checkpoints, gratis, antes de correr la spec completa:**
  - `python -m src.main "hola" --prompt v9; $LASTEXITCODE` da `2`.
  - `$env:LLM_PROVIDER = "foo"; python -m src.main "hola"; $LASTEXITCODE; Remove-Item Env:LLM_PROVIDER`
    da `2`.
  - Los dos comandos gratis del step 7.
  - Al final, `check_cli` da `41/41`.
- **Comparar:** `git diff --no-index ..\M1P1\src\main.py src\main.py`.
- **Preguntas de control:**
  - ¿Qué significa cada código de salida, y qué debería hacer quien llama?
  - ¿Por qué el JSON sale en ASCII y no en UTF-8?
  - ¿Cómo pruebas que un error sale por el camino correcto, si otro sale con el mismo código?

- [ ] **Step 12: Esperar y proponer el commit**

```powershell
git add tests/check_cli.py src/prompts.py src/main.py PLAN.md docs/guias/2.4-cli-robusta.md
git commit -m "feat: códigos de salida, logging y JSON en ASCII en la CLI" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push
```
