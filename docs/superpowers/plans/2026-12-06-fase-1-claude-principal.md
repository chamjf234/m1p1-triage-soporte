# Fase 1: Claude como proveedor principal. Implementation Plan

> **Para quien ejecute:** este plan se ejecuta en la sesión principal, una tarea por turno y sin
> subagentes, con el ciclo del `CLAUDE.md` de `AI Engineer Henry/`:
>
> 1. Implementar y verificar.
> 2. Explicar con las clases. Antes, leer en Notion la sección que cita cada tarea.
> 3. Escribir la guía en `docs/guias/`.
> 4. Esperar y proponer el commit.
>
> Los pasos usan checkboxes (`- [ ]`). Todos los comandos se corren desde `M1P1/`, en PowerShell,
> con el `.venv` activado.

**Goal:** que `python -m src.main "<ticket>"` responda con Claude Haiku 5.5 por defecto, y que
`--provider nvidia` siga andando igual.

**Architecture:** `AnthropicProvider` se suma a `src/providers.py` con el mismo
`complete(messages) -> LLMResult` que `NvidiaProvider`. Adentro resuelve las diferencias de la
API de Anthropic:

- El system va en un parámetro aparte.
- `max_tokens` es obligatorio.
- La respuesta es una lista de bloques con tipo.
- El razonamiento se controla con `ANTHROPIC_EFFORT`.

`main.py` solo lo agrega al registro de proveedores. Que el resto no cambie es la prueba de que
la interfaz común funciona.

**Tech Stack:**

- Python 3.12.4.
- `anthropic` 2.17, nuevo en esta fase.
- `openai` 3.63 y `pydantic` 2.14.
- `python-dotenv` y PyYAML.

Las specs son scripts (`python -m tests.check_*`), sin pytest.

**Diseño:** [`docs/superpowers/specs/2026-12-06-claude-principal-design.md`](../specs/2026-12-06-claude-principal-design.md),
secciones D1, §5 y §10.

**Costo:** la tarea 1 no gasta. La tarea 2 hace 6 llamadas pagas a Haiku 5.5, por menos de
USD 0,002 en total.

---

## Archivos

| Archivo | Tarea | Cambio |
|---|---|---|
| `tests/check_providers.py` (crear) | 1 | Spec de `AnthropicProvider` con un cliente falso, sin API |
| `src/providers.py` (modificar) | 1, 2 | Tarea 1: suma `AnthropicProvider`, saca las menciones a Gemini y corrige el comentario del costo de NVIDIA (hallazgo 4). Tarea 2: deja en el comentario de `max_tokens` lo medido |
| `requirements.txt` (modificar) | 1 | Sale `google-genai` y entra `anthropic` |
| `.env.example` (modificar) | 1 | Salen las variables `GEMINI_*` y entran las `ANTHROPIC_*` |
| `src/main.py` (modificar) | 2 | `anthropic` en el registro y como default |
| `.env` (modificar sin imprimir valores) | 2 | `LLM_PROVIDER`, `ANTHROPIC_MODEL` y `ANTHROPIC_EFFORT` |
| `PLAN.md` (modificar) | 1, 2 | Estado de la fase, lo medido y el hallazgo 4 resuelto |
| `docs/guias/1.1-proveedor-anthropic.md` y `1.2-cli-y-medicion.md` (crear) | 1, 2 | Guías de replicación |

## Verificado al escribir este plan (2026-12-06)

- El código de la tarea 1 pasa su spec 15/15, y `tests/check_schemas.py` sigue en 23/23. Se
  probó en una copia del proyecto, con el SDK 2.17.0.
- `count_tokens`, que es gratis, valida el pedido sin generar nada:
  - Aceptó el pedido que arma `AnthropicProvider`: con `none` midió 484 tokens de entrada, y
    con `low`, 485.
  - Rechazó la combinación `disabled` + `xhigh` con
    `400 output_config.effort 'xhigh' is not supported when thinking is disabled on this model`.
- Sobre `temperature`:
  - El SDK 2.17 no tiene el parámetro: falla con
    `TypeError: Messages.create() got an unexpected keyword argument 'temperature'`.
  - Si se manda por `extra_body`, la API responde
    `400 temperature: Extra inputs are not permitted`.
  - El SDK manda la versión de API `2026-10-21`, que rechaza cualquier valor.
- `--help` lista `{anthropic,nvidia}`, y `--provider gemini` termina con el error de argparse y
  código 2.

## Diferencias con la clase (explicarlas al ejecutar)

- **Cómo se lee la respuesta.** El "Hello World" de M1L1 (Familias de modelos y sus APIs →
  Setup) lee `response.content[0].text` con `claude-haiku-4-5`. En Haiku 5.5 el razonamiento
  viene prendido por defecto, y la respuesta puede empezar con un bloque `thinking`. Por eso
  leemos los bloques por tipo.
- **`max_tokens`.** La lectura usa 256 y nosotros 1024, porque el razonamiento prendido gasta
  del mismo techo. Solo se cobra lo que se genera, así que un techo alto no cuesta nada por sí
  mismo.
- **Temperatura.** M1L1 → Sampling (Aplicación a TicketFlow) recomienda de 0.0 a 0.2 para
  clasificar, pero con Haiku 5.5 no se puede mandar (ver arriba).
  - La consistencia sale del prompt y, desde la fase 2, del structured output.
  - La variabilidad se mide con dos corridas (fase 5).
- **Clases, no una función `ask(provider, prompt)`.** El hands-on de M1L1 usa una función.
  Nosotros usamos una clase por proveedor porque cada una guarda su configuración (cliente,
  modelo y effort), que se arma una sola vez. La idea es la misma: un contrato común que
  devuelve siempre el mismo objeto.
- **La tabla "Diferencias entre proveedores" está desactualizada para Claude.** Dice que tiene
  "soporte limitado" de herramientas y que es "principalmente texto".

---

### Task 1: `AnthropicProvider`, sin llamar a la API

**Files:**
- Create: `tests/check_providers.py`
- Modify: `src/providers.py` (el archivo completo está en el step 4)
- Modify: `requirements.txt`, `.env.example`, `PLAN.md`
- Create: `docs/guias/1.1-proveedor-anthropic.md`

**Notion, antes de explicar:**

- M1L1 → Familias de modelos y sus APIs: Por qué no depender de un solo proveedor; Diferencias
  entre proveedores; Setup: Hello World con múltiples proveedores.
- M0L1 → Dependency Inversion Principle.

- [x] **Step 1: Escribir la spec `tests/check_providers.py`**

```python
"""Especificación ejecutable de AnthropicProvider (src/providers.py), SIN llamar a la API.

Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_providers

¿Cómo se prueba un cliente de una API sin llamarla? Después de crear el proveedor,
reemplazamos su `client` por uno falso que anota lo que recibe y devuelve una respuesta
armada a mano. Así revisamos lo que es NUESTRO (cómo traducimos el pedido y la respuesta)
gratis, rápido y siempre igual. Que la API real conteste se ve en la tarea 2, con una
llamada paga.

Qué tiene que exponer src/providers.py:
    AnthropicProvider -> clase con name="anthropic", un atributo `client` y
                         complete(messages) -> LLMResult
"""
import os
import sys
from types import SimpleNamespace

# Valores falsos: crear el cliente de anthropic NO llama a la API, así que una key
# inventada alcanza. Se fijan ANTES de crear el proveedor, porque los lee en __init__.
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-falsa-para-la-spec"
os.environ["ANTHROPIC_MODEL"] = "claude-haiku-5-5"

try:
    from src.providers import AnthropicProvider
except ImportError as error:
    sys.exit(f"Todavía no existe lo que esta spec importa de src/providers.py:\n  {error}")

resultados = []  # lista de (nombre_del_caso, paso_bien: bool)

MENSAJES = [
    {"role": "system", "content": "Sos un asistente de triage."},
    {"role": "user", "content": "<ticket>\nMe cobraron dos veces.\n</ticket>"},
]

# Así devuelve Claude una respuesta con el razonamiento prendido: una LISTA de bloques
# tipados, y el primero puede ser de razonamiento (con el texto vacío por defecto).
RESPUESTA = SimpleNamespace(
    content=[
        SimpleNamespace(type="thinking", thinking="", signature="firma"),
        SimpleNamespace(type="text", text='{"category": "billing"}'),
    ],
    usage=SimpleNamespace(input_tokens=515, output_tokens=120),
    stop_reason="end_turn",
)


class ClienteFalso:
    """Imita client.messages.create(): guarda los argumentos y devuelve RESPUESTA."""

    def __init__(self):
        self.messages = self  # para que funcione client.messages.create(...)
        self.recibido = None

    def create(self, **kwargs):
        self.recibido = kwargs
        return RESPUESTA


def llamar(effort):
    """Crea un proveedor con ese ANTHROPIC_EFFORT, lo llama con el cliente falso y
    devuelve (lo que recibió la API, el LLMResult)."""
    os.environ["ANTHROPIC_EFFORT"] = effort
    provider = AnthropicProvider()
    provider.client = ClienteFalso()
    resultado = provider.complete(MENSAJES)
    return provider.client.recibido, resultado


# ---------- El pedido que armamos ----------
pedido, resultado = llamar("none")
resultados.append(("el system va en el parámetro system=", pedido.get("system") == "Sos un asistente de triage."))
resultados.append((
    "messages lleva solo el mensaje del usuario (la API no acepta el rol system ahí)",
    [m["role"] for m in pedido["messages"]] == ["user"],
))
resultados.append(("manda max_tokens (es obligatorio en esta API)", isinstance(pedido.get("max_tokens"), int)))
resultados.append(("NO manda temperature (la API responde 400 a cualquier valor)", "temperature" not in pedido))
resultados.append(("manda el modelo de ANTHROPIC_MODEL", pedido.get("model") == "claude-haiku-5-5"))
resultados.append(("effort none -> thinking disabled", pedido.get("thinking") == {"type": "disabled"}))
resultados.append(("effort none -> sin output_config (effort queda en el default)", "output_config" not in pedido))

pedido_low, _ = llamar("low")
resultados.append(("effort low -> output_config con effort low", pedido_low.get("output_config") == {"effort": "low"}))
resultados.append(("effort low -> sin thinking (queda el adaptativo por defecto)", "thinking" not in pedido_low))

# ---------- La respuesta que devolvemos ----------
resultados.append(("text toma solo los bloques de texto, no el de razonamiento", resultado.text == '{"category": "billing"}'))
resultados.append(("provider es 'anthropic'", resultado.provider == "anthropic"))
resultados.append(("tokens de entrada desde usage.input_tokens", resultado.prompt_tokens == 515))
resultados.append(("tokens de salida desde usage.output_tokens", resultado.completion_tokens == 120))
resultados.append(("latency_s es un número >= 0", isinstance(resultado.latency_s, float) and resultado.latency_s >= 0))

# ---------- Configuración incompleta ----------
del os.environ["ANTHROPIC_MODEL"]
try:
    AnthropicProvider()
    resultados.append(("sin ANTHROPIC_MODEL -> RuntimeError  -> no falló", False))
except RuntimeError:
    resultados.append(("sin ANTHROPIC_MODEL -> RuntimeError", True))

# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")

sys.exit(1 if fallas else 0)
```

- [x] **Step 2: Correrla y ver que falla**

Run: `python -m tests.check_providers`

Expected: exit 1, con

```text
Todavía no existe lo que esta spec importa de src/providers.py:
  cannot import name 'AnthropicProvider' from 'src.providers' (...)
```

- [x] **Step 3: Cambiar Gemini por Anthropic en las dependencias e instalar**

`requirements.txt` completo:

```text
# Sin versiones fijas todavía: cuando funcione, congelalas con `pip freeze`.
# Guardalo como UTF-8 (el de M1 quedó en UTF-16 por PowerShell y pip lo lee mal en otros sistemas).
anthropic       # cliente para Claude (proveedor principal)
openai          # cliente para NVIDIA (API compatible con OpenAI)
pydantic        # contrato {answer, confidence, category, actions}
python-dotenv   # carga .env
pyyaml          # prompts versionados
```

Run: `pip install -r requirements.txt`

Expected: `Successfully installed anthropic-2.17.0 ...` (o una versión más nueva), junto con
algunas dependencias que faltaban, como `docstring-parser`. `google-genai` queda instalado en el
`.venv`, pero nada lo importa, y desaparece cuando se recrea el entorno.

Run: `python -c "import anthropic; print(anthropic.__version__)"`

Expected: `2.17.0` o más nuevo. Si la versión mayor no es 2, parar: este plan se verificó con la
2.x.

- [x] **Step 4: Escribir `src/providers.py` (archivo completo)**

Suma `AnthropicProvider`, cambia los docstrings que anunciaban Gemini y corrige el comentario del
costo de NVIDIA (hallazgo 4 de la verificación).

```python
"""Clientes de LLM (M1L1).

Dos proveedores con el MISMO método, complete(messages) -> LLMResult:
- AnthropicProvider (Claude): el principal desde la fase 1.
- NvidiaProvider (NIM, API compatible con OpenAI): el secundario.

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
    - la respuesta es una lista de bloques con tipo, y puede empezar con uno de razonamiento.
    """

    name = "anthropic"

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

    def complete(self, messages: list[dict]) -> LLMResult:
        """Envía los mensajes y devuelve un LLMResult."""
        # La API de Claude no acepta el rol "system" dentro de messages: va en system=.
        # build_messages() arma la lista con el formato de OpenAI; la separamos acá.
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        kwargs = {
            "model": self.model,
            "messages": [m for m in messages if m["role"] != "system"],
            # Obligatorio en esta API (en la de OpenAI es opcional). El razonamiento, si
            # está prendido, también gasta de este techo. Valor inicial; la tarea 2 de la
            # fase 1 lo confirma con tokens medidos.
            "max_tokens": 1024,
        }
        if system:
            kwargs["system"] = system
        # Sin temperature: el SDK 2.x ya no tiene ese parámetro, y la API (versión
        # 2026-10-21, la que manda el SDK) responde 400 a cualquier valor. La consistencia
        # la buscamos con el prompt y, en la fase 2, con structured output.
        if self.effort == "none":
            # Válido solo con effort en high o menos; sin output_config queda en medium.
            kwargs["thinking"] = {"type": "disabled"}
        else:
            kwargs["output_config"] = {"effort": self.effort}

        start = time.perf_counter()
        response = self.client.messages.create(**kwargs)
        latency = time.perf_counter() - start

        return LLMResult(
            # Los bloques se leen por TIPO, no por posición: con el razonamiento prendido
            # la respuesta empieza con un bloque "thinking", y content[0].text (como en la
            # lectura, que usaba Haiku 4.5) fallaría.
            text="".join(b.text for b in response.content if b.type == "text"),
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

    def complete(self, messages: list[dict]) -> LLMResult:
        """Envía los mensajes y devuelve un LLMResult."""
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
            # Si el modelo se queda corto, el JSON sale truncado y lo atrapa la validación
            # (paso 3); ese caso ya está en tests/check_schemas.py.
            max_tokens=600,
            # Parámetro estándar de la API de OpenAI. Probamos tres formas de apagar el
            # razonamiento y las tres funcionan; elegimos esta porque no depende del
            # chat template de NVIDIA (chat_template_kwargs). Escribir "/no_think" en
            # el prompt NO funcionó en este modelo.
            reasoning_effort=self.reasoning_effort,
        )
        latency = time.perf_counter() - start

        # usage puede venir vacío en algunos proveedores (M1L1): si pusiéramos 0, el
        # costo quedaría registrado en 0 sin ningún aviso. None deja claro "no lo sabemos".
        usage = response.usage
        return LLMResult(
            # content puede ser None (por ejemplo, si el modelo solo "razonó" y se quedó
            # sin tokens). "" mantiene el tipo str y deja que la validación lo rechace.
            text=response.choices[0].message.content or "",
            provider=self.name,
            model=self.model,
            prompt_tokens=usage.prompt_tokens if usage else None,
            completion_tokens=usage.completion_tokens if usage else None,
            latency_s=round(latency, 3),
        )
```

- [x] **Step 5: Correr la spec**

Run: `python -m tests.check_providers`

Expected: 15 líneas `OK` y `15/15 casos OK`, con exit 0.

- [x] **Step 6: Confirmar que el contrato no se tocó**

Run: `python -m tests.check_schemas`

Expected: `23/23 casos OK`.

- [x] **Step 7: Actualizar `.env.example` (completo)**

```text
# Copiá este archivo a .env y completá los valores. .env nunca se sube a Git.
# Proveedores: Claude (Anthropic, el principal) y NVIDIA (API compatible con OpenAI, el
# secundario). Keys en console.anthropic.com y build.nvidia.com.

# Proveedor por defecto si la CLI no recibe --provider: anthropic | nvidia
LLM_PROVIDER=anthropic

ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=claude-haiku-5-5
# none | low | medium | high, igual que NVIDIA_REASONING_EFFORT. none = sin razonamiento.
ANTHROPIC_EFFORT=none

NVIDIA_API_KEY=
NVIDIA_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b
# none | low | medium | high. none = sin razonamiento oculto (más barato y rápido).
NVIDIA_REASONING_EFFORT=none
```

- [x] **Step 8: Marcar el hallazgo 4 como resuelto en `PLAN.md`**

- En la tabla "Pendientes de la verificación del 2026-12-03", la fila 4 pasa a
  `Resuelto en la fase 1, tarea 1`.
- En la sección "Fase 0", el párrafo "Antes de la guía 0.3 se corrigen comentarios…" pasa a
  decir que los de `providers.py` (el del costo y los que anunciaban Gemini) se corrigieron en
  esta tarea. El de `main.py` que anuncia Gemini se corrige en la tarea 2, que es la que toca
  ese archivo. *(Corregido al ejecutar: la versión original decía que todos se corregían en la
  tarea 1.)*

- [x] **Step 9: Explicar el paso**

Es el punto 4 del ciclo del `CLAUDE.md`. Se apoya en las secciones de Notion de arriba y en las
diferencias con la clase. Decisiones a defender:

- **El patrón adaptador.** Por qué la traducción al formato de Anthropic vive en el proveedor y
  no en `build_messages()`.
- **`ANTHROPIC_EFFORT`.** Por qué usa los mismos valores que NVIDIA, por qué `none` es el
  default y cómo se traduce: `none` → `thinking` disabled; el resto → `output_config.effort`.
- **La configuración del cliente.** `api_key` explícita, `timeout=60` y `max_retries` en su
  default, comparado con NVIDIA.
- **El cliente falso de la spec.** Qué prueba (nuestra traducción) y qué no (que la API real
  conteste: eso va en la tarea 2).

- [x] **Step 10: Escribir la guía `docs/guias/1.1-proveedor-anthropic.md`**

Los comandos se corren desde `M1P1-practica/`. La guía incluye:

- **Orden de construcción:**
  1. Copiar `tests/check_providers.py` de la referencia y verla fallar.
  2. Cambiar `requirements.txt` y correr `pip install -r requirements.txt`.
  3. Escribir `AnthropicProvider` en tu `src/providers.py`.
  4. Actualizar `.env.example`.
- **Checkpoints:** los de los steps 2, 3, 5 y 6, con su salida esperada.
- **Cómo comparar con la referencia:** `git diff --no-index ..\M1P1\src\providers.py src\providers.py`.
- **2 o 3 preguntas tipo entrevista.** Por ejemplo:
  - ¿Qué rompe leer `content[0].text`?
  - ¿Por qué el system no va dentro de `messages`?
  - ¿Qué no puede probar un cliente falso?

- [x] **Step 11: Esperar y proponer el commit**

Se hace cuando lo apruebes.

```powershell
git add tests/check_providers.py src/providers.py requirements.txt .env.example PLAN.md docs/guias/1.1-proveedor-anthropic.md docs/guias/0.1-entorno-y-contrato.md docs/superpowers/plans/2026-12-06-fase-1-claude-principal.md
git commit -m "feat: agregar AnthropicProvider (Claude Haiku 5.5)" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

*(Corregido al ejecutar: se suman la guía 0.1 y este plan. La 0.1 copia el `.env.example` nuevo,
que trae `LLM_PROVIDER=anthropic`. Con eso, el `main.py` de la 0.3, que solo conoce NVIDIA,
terminaría en `KeyError`, así que la 0.1 ahora pide poner `nvidia`. También se borra su nota sobre
`google-genai`. El plan, por la corrección del step 8 y por los checkboxes.)*

---

### Task 2: Claude por defecto en la CLI y primera medición (paga)

**Files:**
- Modify: `src/main.py` (5 cambios, en el step 1)
- Modify: `.env` (3 claves, sin imprimir valores)
- Modify: `src/providers.py` (solo el comentario de `max_tokens`, con lo medido)
- Modify: `PLAN.md`
- Create: `docs/guias/1.2-cli-y-medicion.md`

**Notion, antes de explicar:**

- M1L1 → Sampling, temperatura y top-p: Aplicación a TicketFlow.
- M1L1 → Costo por token: Fórmula de costo; De la fracción de centavo a la escala real.

**Costo:** 6 llamadas a Haiku 5.5 (los steps 4 y 5), por menos de USD 0,002. La llamada a NVIDIA
del step 7 es gratis.

- [x] **Step 1: Cambiar `src/main.py`**

Son 5 reemplazos exactos.

1. El docstring, de "Estado" en adelante:

```python
# Antes
Estado (paso 2 de PLAN.md): imprime la respuesta CRUDA del modelo, sin validar.
Pendiente:
    paso 3 -> validar con schemas.TriageResponse y reintentar si falla
    paso 4 -> registrar métricas en data/metrics.jsonl
    paso 9 -> guardrails de entrada y salida
# Después
Estado (fase 1 de PLAN.md): imprime la respuesta CRUDA del modelo, sin validar.
Pendiente:
    fase 2 -> validar con schemas.TriageResponse y reintentar si falla
    fase 3 -> fallback de Claude a NVIDIA
    fase 4 -> registrar métricas en data/metrics.jsonl
    fase 7 -> guardrails de entrada y salida
```

2. El import:

```python
# Antes
from src.providers import NvidiaProvider
# Después
from src.providers import AnthropicProvider, NvidiaProvider
```

3. El registro:

```python
# Antes
# Registro de proveedores: nombre en la CLI -> clase.
# Agregar Gemini en el paso 5 = una línea acá, sin tocar el resto de main.py.
PROVIDERS = {
    "nvidia": NvidiaProvider,
}
# Después
# Registro de proveedores: nombre en la CLI -> clase. Sumar Claude en la fase 1 fue
# una línea acá: el resto de main.py no cambió, porque solo usa complete().
PROVIDERS = {
    "anthropic": AnthropicProvider,
    "nvidia": NvidiaProvider,
}
```

4. El default de `--provider`:

```python
# Antes
        default=os.getenv("LLM_PROVIDER", "nvidia"),
# Después
        # Claude es el principal (fase 1); LLM_PROVIDER en .env puede cambiarlo.
        default=os.getenv("LLM_PROVIDER", "anthropic"),
```

5. El comentario de stderr:

```python
# Antes
    # Datos de la llamada a stderr (paso 4: esto pasa a data/metrics.jsonl).
# Después
    # Datos de la llamada a stderr (fase 4: esto pasa a data/metrics.jsonl).
```

- [x] **Step 2: Chequeos gratis de la CLI**

Run: `python -m src.main --help`

Expected: aparece `--provider {anthropic,nvidia}`.

Run: `python -m src.main "x" --provider gemini; $LASTEXITCODE`

Expected:
`main.py: error: argument --provider: invalid choice: 'gemini' (choose from 'anthropic', 'nvidia')`
y después `2`.

- [x] **Step 3: Actualizar `M1P1/.env` sin mostrar ningún valor**

El script reescribe solo esas tres claves y no imprime nada del archivo:

```powershell
@'
from pathlib import Path
p = Path(".env")
nuevas = {"LLM_PROVIDER": "anthropic", "ANTHROPIC_MODEL": "claude-haiku-5-5", "ANTHROPIC_EFFORT": "none"}
salida = []
for linea in p.read_text(encoding="utf-8").splitlines():
    clave = linea.split("=", 1)[0].strip()
    salida.append(f"{clave}={nuevas.pop(clave)}" if clave in nuevas else linea)
salida += [f"{k}={v}" for k, v in nuevas.items()]
p.write_text("\n".join(salida) + "\n", encoding="utf-8")
print("claves escritas: LLM_PROVIDER, ANTHROPIC_MODEL, ANTHROPIC_EFFORT")
'@ | python -
```

Run:
`python -c "from dotenv import dotenv_values as d; v = d('.env'); print({k: v.get(k) for k in ('LLM_PROVIDER', 'ANTHROPIC_MODEL', 'ANTHROPIC_EFFORT')}, 'ANTHROPIC_API_KEY' in v)"`

Expected:
`{'LLM_PROVIDER': 'anthropic', 'ANTHROPIC_MODEL': 'claude-haiku-5-5', 'ANTHROPIC_EFFORT': 'none'} True`

- [x] **Step 4: Primera llamada paga (~USD 0,0003)**

```powershell
python -m src.main "Me cobraron dos veces la suscripción de agosto y necesito la factura corregida para mi contador."
```

Expected:

- **stderr:** `[anthropic/claude-haiku-5-5] <1 a 4>s | tokens in=<~509> out=<100 a 300>`. Con
  `count_tokens` este ticket midió 509 de entrada; `out` es lo nuevo que se mide.
- **stdout:** un JSON completo (cierra con `}`) con `"category": "billing"`.

Si stdout sale vacío o el JSON queda cortado, se aplica la regla del step 6.

- [x] **Step 5: Medir `none` contra `low` (5 llamadas más)**

`load_dotenv` no pisa una variable que ya existe en el entorno, así que `$env:ANTHROPIC_EFFORT`
gana sobre el `.env` mientras dure la sesión de PowerShell.

```powershell
$t1 = "Me cobraron dos veces la suscripción de agosto y necesito la factura corregida para mi contador."
$t2 = "Desde ayer el módulo de inventario tira error 500 al exportar a Excel y no puedo cerrar el mes."
$t3 = "Cambié de celular y ya no me llega el código para entrar. El admin de mi empresa se fue y nadie me puede dar permisos."
python -m src.main $t2
python -m src.main $t3
$env:ANTHROPIC_EFFORT = "low"
python -m src.main $t1
python -m src.main $t2
python -m src.main $t3
Remove-Item Env:ANTHROPIC_EFFORT
```

Anotar las 6 corridas (el step 4 es la fila t1/none):

| Ticket | effort | in | out | Latencia (s) | category | ¿JSON completo? |
|---|---|---|---|---|---|---|

Expected:

- Categorías `billing`, `technical` y `account`.
- Con `none`, `out` entre 100 y 300 y una latencia de 1 a 4 s.
- Con `low`, `out` igual o mayor: Haiku puede saltarse el razonamiento en los pedidos simples, y
  si razona, esos tokens suman.

*(Medido al ejecutar, 2026-12-06: categorías correctas y latencias de 2,6 a 3,1 s, como se
esperaba. Pero `out` dio de 344 a 457 con `none`, por encima de lo estimado: Claude escribe
respuestas más largas que NVIDIA y su tokenizer cuenta más tokens por texto. Con `low`, `out`
varió entre -31 y +15. La tabla está en `PLAN.md` → Fase 1 → Medido.)*

- [x] **Step 6: Decidir con lo medido**

- **`max_tokens`:**
  - Si ninguna salida pasó de 700 tokens y ningún JSON quedó cortado, queda en 1024.
  - Si no, se sube a 2048 en `providers.py` y se repite ese caso.
- **`ANTHROPIC_EFFORT`:** queda en `none` por defecto. Con 3 tickets no se puede medir calidad.
  Los tokens y la latencia que suma `low` se anotan para el experimento de la fase 6.

- [x] **Step 7: Confirmar que NVIDIA sigue igual (gratis)**

```powershell
python -m src.main $t1 --provider nvidia
```

Expected:

- **stderr:** `[nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b] ...`. El "nvidia/nvidia" es el
  hallazgo 5, que se resuelve en la fase 2.
- **stdout:** un JSON con `"category": "billing"`.

- [x] **Step 8: Dejar lo medido en el código**

En `src/providers.py`, dentro de `AnthropicProvider.complete`, se reemplazan estas tres líneas:

```python
            # Obligatorio en esta API (en la de OpenAI es opcional). El razonamiento, si
            # está prendido, también gasta de este techo. Valor inicial; la tarea 2 de la
            # fase 1 lo confirma con tokens medidos.
```

por estas, con los números de la tabla del step 5 (y el techo nuevo, si cambió en el step 6):

```python
            # Obligatorio en esta API (en la de OpenAI es opcional). El razonamiento, si
            # está prendido, también gasta de este techo. Medido el AAAA-MM-DD con el prompt
            # v1 y 3 tickets: N a M tokens de salida con effort none, y N a M con low. 1024
            # deja margen sin regalar: solo se cobra lo que se genera.
```

Run: `python -m tests.check_providers`

Expected: `15/15 casos OK`.

- [x] **Step 9: Actualizar `PLAN.md`**

- En la tabla de fases, la fase 1 pasa a `**Hecha** (AAAA-MM-DD)`.
- En "### Fase 1", se agrega un ítem "Medido:" con la tabla del step 5 y el costo por ticket.
  El costo se calcula con la fórmula de M1L1: `in × 0,10 / 1e6 + out × 0,50 / 1e6`.

- [x] **Step 10: Explicar el paso**

Decisiones a defender:

- **Claude como default.** Por qué `anthropic` es el default en el código y en el `.env`.
- **Variables de entorno.** Por qué `$env:` gana sobre `.env` (`load_dotenv` usa
  `override=False`).
- **El costo, con los números medidos:**
  - Por ticket.
  - Al volumen de Nubbix, ~12k tickets/mes (fila 18(d) del repaso).
  - Comparado con NVIDIA, que es gratis.
- **Qué mostró `low` contra `none`,** y por qué eso no alcanza para cambiar el default.

- [x] **Step 11: Escribir la guía `docs/guias/1.2-cli-y-medicion.md`**

Los comandos se corren desde `M1P1-practica/`. La guía incluye:

- **Orden de construcción:**
  1. Los 5 cambios de `main.py`.
  2. Tu `.env`, a mano: completas `ANTHROPIC_API_KEY` y vuelves `LLM_PROVIDER` a `anthropic`.
     `ANTHROPIC_MODEL` y `ANTHROPIC_EFFORT` ya están, porque vinieron con la plantilla en la 0.1.
     *(Corregido al ejecutar la tarea 1: la guía 0.1 copia la plantilla nueva y pide
     `LLM_PROVIDER=nvidia` hasta esta guía.)*
  3. Los chequeos gratis del step 2.
  4. Una sola llamada paga, la del step 4. Medir las 6 corridas es opcional, para cuidar el
     crédito.
- **Cómo comparar con la referencia:** `git diff --no-index ..\M1P1\src\main.py src\main.py`.
- **2 o 3 preguntas tipo entrevista.** Por ejemplo:
  - ¿Por qué sumar un proveedor no tocó la lógica de `main.py`?
  - ¿Cuánto cuesta un ticket y cómo lo calculaste?
  - ¿Por qué no hay `temperature=0` y qué se pierde?

- [ ] **Step 12: Esperar y proponer el commit**

Se hace cuando lo apruebes. `.env` no se sube: está en `.gitignore`.

```powershell
git add src/main.py src/providers.py PLAN.md docs/guias/1.2-cli-y-medicion.md docs/superpowers/plans/2026-12-06-fase-1-claude-principal.md
git commit -m "feat: usar Claude Haiku 5.5 como proveedor por defecto" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

*(Corregido al ejecutar: se suma este plan, por los checkboxes y la nota de lo medido.)*
