# Fase 1: contrato garantizado. Implementation Plan

> **Reemplazado el 2026-12-06. No ejecutar tal cual.** Claude pasó a ser el proveedor principal
> (ver `docs/superpowers/specs/2026-12-06-claude-principal-design.md`). Este contrato ahora es la
> **fase 2**, y su plan se reescribe para los dos proveedores cuando le toque. Se reutilizan de
> acá las tareas, las specs y `MAX_ATTEMPTS = 3`. Cambian tres cosas:
>
> - Claude pide structured output con `output_config`.
> - Los errores se separan en transitorios y permanentes, y hay un código de salida 3 para el
>   refusal.
> - Las menciones a Gemini dejan de aplicar.
>
> **Reescrito el 2026-12-07:** [`2026-12-07-fase-2-contrato-garantizado.md`](2026-12-07-fase-2-contrato-garantizado.md).

> **Para quien ejecute:** este plan se ejecuta en la sesión principal, una tarea por turno y sin
> subagentes, con el ciclo del `CLAUDE.md` de `AI Engineer Henry/`:
> 1. Implementar y verificar.
> 2. Explicar con las clases.
> 3. Escribir la guía en `docs/guias/`.
> 4. Esperar y proponer el commit.
>
> Los pasos usan checkboxes (`- [ ]`). Todos los comandos se corren desde `M1P1/` con el
> `.venv` activado.

**Goal:** que la CLI devuelva siempre un JSON que cumple el contrato, o falle con un código de
salida claro y sin traceback.

**Architecture:** tres capas, y cada una cubre lo que la anterior no puede:
1. El proveedor pide structured output, con un `json_schema` generado desde `TriageResponse`.
   Así el modelo no puede salirse del schema.
2. Un módulo nuevo, `src/triage.py`, valida con Pydantic y reintenta poniendo el error en el
   system prompt, porque forzar la estructura no elimina los fallos.
3. `main.py` traduce cada error tipado a un código de salida (2 = no se llamó al modelo,
   1 = se llamó y falló) y escribe el JSON en ASCII puro.

**Tech Stack:** Python 3.12, openai 3.63 (contra NVIDIA NIM), pydantic 2.14, python-dotenv y
PyYAML. Las specs son scripts (`python -m tests.check_*`), sin pytest.

---

## Archivos

| Archivo | Tarea | Responsabilidad |
|---|---|---|
| `src/providers.py` (modificar) | 1 | Pedir structured output y traducir los errores del SDK a `ConfigError` / `ProviderError` |
| `src/triage.py` (crear) | 2 | Validar, reintentar con el error y fallar con `InvalidTicketError` / `ContractError` |
| `tests/check_triage.py` (crear) | 2 | Spec de `triage` con un proveedor falso (sin API) |
| `src/prompts.py` (modificar) | 3 | `available_versions()` para validar `--prompt` |
| `src/main.py` (modificar en 1, reescribir en 3) | 1, 3 | Errores tipados → códigos de salida, JSON en ASCII y logging |
| `tests/check_cli.py` (crear) | 3 | Spec de la CLI vista desde afuera (subproceso) |
| `docs/guias/1.1-…`, `1.2-…` y `1.3-…` (crear) | 1, 2, 3 | Guías de replicación |
| `PLAN.md` (modificar) | 3 | Estado de la fase |

## Diferencias con la clase (explicarlas al ejecutar)

- **Backoff.** Usamos los reintentos del SDK de openai (`max_retries=3`) en vez de escribir el
  backoff a mano (M1L1 → Implementación de un backoff con Retry-After). Es la misma estrategia:
  backoff exponencial con jitter que respeta Retry-After. Medido: 0.45 s, 0.84 s y 1.85 s.
- **Structured output.** Usamos `response_format` `json_schema` en lugar de tool calling
  (M1L3 → Dos estrategias para obtener una salida estructurada). Las dos restringen la salida,
  pero tool calling cuesta 428 tokens de entrada más por request en NVIDIA (762 contra 334).
  El principio de "el schema no se escribe dos veces" se mantiene.
- **Códigos de error.** Usamos códigos de salida 2 y 1 en lugar de HTTP 400 y 502 (M1L3 → De la
  excepción al código de estado HTTP), porque esto es una CLI. Si en la fase 7 se hace FastAPI,
  el mapeo es directo.
- **Nombres.** Los identificadores van en inglés: `InvalidTicketError` equivale a
  `ConsultaInvalidaError` y `ContractError` a `ContratoInvalidoError`.

---

### Task 1: structured output y errores tipados en el proveedor

**Files:**
- Modify: `src/providers.py` (docstring e imports, `__init__` y `complete`)
- Modify: `src/main.py` (pasar el schema; es un cambio temporal hasta la tarea 3)
- Create: `docs/guias/1.1-structured-output.md`

**Notion, antes de explicar:**
- M1L3 → JSON Schema y modo JSON; Tool use / function calling (sobre todo "El schema no se
  escribe dos veces").
- M1L1 → Rate limits y manejo de errores.
- M0L2 → Manejo de excepciones.

- [ ] **Step 1: Reemplazar el docstring y los imports de `src/providers.py` (líneas 1-12) y agregar las excepciones**

```python
"""Clientes de LLM (M1L1).

Cada proveedor expone el mismo método, complete(messages, schema) -> LLMResult, y el resto
del código depende de ese método, no de NVIDIA ni de Gemini. Es la inversión de
dependencias (la D de SOLID, M0): en la fase 3 se suma Gemini y nadie más se entera.
"""
import os
import time
from dataclasses import dataclass

import openai
from openai import OpenAI


class ConfigError(Exception):
    """Falta configuración en .env. Se detecta antes de llamar al modelo (main.py sale con 2)."""


class ProviderError(Exception):
    """El proveedor falló incluso después de los reintentos del SDK (main.py sale con 1).

    Cada proveedor traduce los errores de SU SDK a esta excepción. Así main.py atrapa un
    solo tipo y no depende de openai (ni, en la fase 3, de google-genai, que tiene otros).
    """
```

- [ ] **Step 2: En `__init__`, cambiar el `RuntimeError` por `ConfigError`**

```python
        if not api_key or not self.model:
            raise ConfigError("Faltan NVIDIA_API_KEY o NVIDIA_MODEL en .env (ver .env.example)")
```

- [ ] **Step 3: Reemplazar `complete` desde su firma hasta `latency = time.perf_counter() - start`**

El bloque de `usage` y el `return LLMResult(...)` quedan igual.

```python
    def complete(self, messages: list[dict], schema: dict) -> LLMResult:
        """Envía los mensajes y pide una respuesta que cumpla `schema` (un JSON Schema)."""
        # perf_counter y no time.time(): es un reloj monotónico pensado para medir
        # duraciones (time.time puede saltar si el sistema ajusta la hora).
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
                # Si el modelo se queda corto, el JSON sale truncado y lo atrapa la validación
                # de triage.py, que reintenta.
                max_tokens=600,
                # Parámetro estándar de la API de OpenAI. Probamos tres formas de apagar el
                # razonamiento y las tres funcionan; elegimos esta porque no depende del
                # chat template de NVIDIA (chat_template_kwargs). Escribir "/no_think" en
                # el prompt NO funcionó en este modelo.
                reasoning_effort=self.reasoning_effort,
                # Structured output (M1L3, JSON Schema y modo JSON): NVIDIA restringe la
                # generación al schema token por token, así que el modelo no puede escribir
                # algo fuera del contrato. Medido el 2026-12-04: con un system prompt que
                # pedía un poema, igual devolvió el JSON del contrato. Alternativas medidas:
                # {"type": "json_object"} solo garantiza JSON válido, no los campos; tool
                # calling también restringe, pero cuesta 762 tokens de entrada contra 334.
                # "strict": True no cambió nada en NVIDIA, así que no lo pasamos.
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "triage", "schema": schema},
                },
            )
        except openai.APIError as error:
            # Llegamos acá después de los reintentos del SDK (max_retries=3 para conexión,
            # 429 y 5xx) o ante un error que no tiene sentido reintentar (401/403 por key
            # inválida, 400 por un pedido mal armado). "from error" guarda el error original
            # como causa (__cause__): si alguien imprime el traceback, ve los dos.
            raise ProviderError(f"{self.name}: {error}") from error
        latency = time.perf_counter() - start
```

- [ ] **Step 4: Ajustar `src/main.py` para que siga andando (temporal; la tarea 3 lo reescribe)**

Agregar el import y pasar el schema:

```python
from src.schemas import TriageResponse
```

```python
    result = provider.complete(messages, TriageResponse.model_json_schema())
```

- [ ] **Step 5: Verificar que la CLI sigue funcionando**

Run: `python -m src.main "me cobraron dos veces la suscripción"`
Expected:
- stderr: `[nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b] ~2s | tokens in=~334 out=~120`.
- stdout: un JSON con `"category": "billing"`.

- [ ] **Step 6: Verificar que el schema restringe la salida (la prueba del poema)**

```powershell
@'
from dotenv import load_dotenv
load_dotenv(".env")
from src.providers import NvidiaProvider
from src.schemas import TriageResponse
mensajes = [
    {"role": "system", "content": "Escribe un poema de dos versos sobre el mar."},
    {"role": "user", "content": "hola"},
]
r = NvidiaProvider().complete(mensajes, TriageResponse.model_json_schema())
print(r.text)
print(TriageResponse.model_validate_json(r.text))
'@ | python -
```

Expected: un JSON del contrato (no un poema suelto) y la línea `answer='...' confidence=...
category='...' actions=[...]`. Es probable que el poema aparezca DENTRO de `answer`. La
estructura está garantizada, pero el contenido no; para eso están los guardrails (fase 6) y
los evals (fase 4).

- [ ] **Step 7: Verificar que un error de API sale como `ProviderError`**

```powershell
$env:NVIDIA_API_KEY = "nvapi-falsa"; python -m src.main "hola"; Remove-Item Env:NVIDIA_API_KEY
```

Expected: todavía hay traceback (main.py lo atrapa recién en la tarea 3). Muestra
`openai.PermissionDeniedError: Error code: 403`, después "The above exception was the direct
cause of the following exception:" y la última línea es
`src.providers.ProviderError: nvidia: Error code: 403 - ...`.

- [ ] **Step 8: Explicar, escribir `docs/guias/1.1-structured-output.md` y proponer el commit**

```powershell
git add src/providers.py src/main.py docs/guias/1.1-structured-output.md
git commit -m "feat: structured output con json_schema y errores tipados del proveedor" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: validación con reintento (`src/triage.py`)

**Files:**
- Create: `tests/check_triage.py`
- Create: `src/triage.py`
- Create: `docs/guias/1.2-validacion-y-reintento.md`

**Notion, antes de explicar:** M1L3 → Validación con Pydantic; Reintentos ante parsing fallido
(las tres subsecciones); Errores tipados → No todos los errores merecen el mismo tratamiento.

- [ ] **Step 1: Escribir la spec `tests/check_triage.py`**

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
    from src.triage import MAX_ATTEMPTS, ContractError, InvalidTicketError, triage
except ImportError as error:
    sys.exit(f"Todavía no existe lo que esta spec importa:\n  {error}")

# triage.py avisa cada reintento con log.warning. Acá esos avisos son esperables, así que
# los apagamos para que el reporte se lea limpio.
logging.disable(logging.CRITICAL)

VALIDA = '{"answer": "Revisamos el doble cobro.", "confidence": 0.9, "category": "billing", "actions": ["Verificar cargos"]}'
MAYUSCULA = VALIDA.replace('"billing"', '"Billing"')  # JSON bien formado que viola el contrato
TRUNCADA = VALIDA[:40]  # JSON roto, como cuando se acaba max_tokens
PROMPT = {"system": "Clasifica el ticket.", "user": "<ticket>\n{ticket}\n</ticket>"}
TICKET = "me cobraron dos veces"
AVISO = "Tu respuesta anterior fue inválida"


class FakeProvider:
    """Devuelve las respuestas en orden (la última se repite) y anota lo que recibió."""

    def __init__(self, *respuestas):
        self.respuestas = respuestas
        self.systems = []  # system prompt de cada llamada, en orden
        self.users = []  # mensaje del usuario de cada llamada

    def complete(self, messages, schema):
        # Guardamos el string tal como llegó en ESTA llamada: si triage lo cambia después,
        # el registro no se altera (los str de Python son inmutables).
        self.systems.append(messages[0]["content"])
        self.users.append(messages[1]["content"])
        texto = self.respuestas[min(len(self.systems), len(self.respuestas)) - 1]
        return LLMResult(text=texto, provider="fake", model="fake", prompt_tokens=1,
                         completion_tokens=1, latency_s=0.0)


resultados = []  # lista de (nombre_del_caso, paso_bien: bool)


def check(nombre, ok):
    resultados.append((nombre, bool(ok)))


# 1. Válida de entrada: una sola llamada y sin aviso de error.
fake = FakeProvider(VALIDA)
respuesta = triage(TICKET, fake, PROMPT)
check("válida al primer intento -> devuelve la respuesta", respuesta.category == "billing")
check("válida al primer intento -> 1 llamada", len(fake.systems) == 1)
check("válida al primer intento -> sin aviso de error", AVISO not in fake.systems[0])

# 2. Inválida y después válida: reintenta UNA vez, con el error en el system prompt.
fake = FakeProvider(MAYUSCULA, VALIDA)
triage(TICKET, fake, PROMPT)
check("inválida y luego válida -> 2 llamadas", len(fake.systems) == 2)
check("el 2º intento lleva el aviso en el system", AVISO in fake.systems[1])
check("el aviso nombra el campo que falló (category)", "category" in fake.systems[1])
check("el mensaje del usuario no cambia entre intentos", fake.users[0] == fake.users[1])

# 3. JSON truncado: también se reintenta (lo atrapa el mismo except).
fake = FakeProvider(TRUNCADA, VALIDA)
triage(TICKET, fake, PROMPT)
check("JSON truncado -> reintenta y se recupera", len(fake.systems) == 2)

# 4. Siempre inválida: ContractError después de exactamente MAX_ATTEMPTS llamadas.
fake = FakeProvider(MAYUSCULA)
try:
    triage(TICKET, fake, PROMPT)
    check("siempre inválida -> ContractError", False)
except ContractError:
    check("siempre inválida -> ContractError", True)
check(f"siempre inválida -> exactamente {MAX_ATTEMPTS} llamadas", len(fake.systems) == MAX_ATTEMPTS)
check("el aviso no se acumula (1 por system prompt)", fake.systems[-1].count(AVISO) == 1)

# 5. Ticket vacío: InvalidTicketError sin gastar ni una llamada.
fake = FakeProvider(VALIDA)
try:
    triage("   ", fake, PROMPT)
    check("ticket vacío -> InvalidTicketError", False)
except InvalidTicketError:
    check("ticket vacío -> InvalidTicketError", True)
check("ticket vacío -> 0 llamadas", len(fake.systems) == 0)


# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
```

- [ ] **Step 2: Correr la spec y ver que falla**

Run: `python -m tests.check_triage`
Expected:
```
Todavía no existe lo que esta spec importa:
  No module named 'src.triage'
```

- [ ] **Step 3: Escribir `src/triage.py`**

```python
"""Triage con contrato garantizado (M1L3).

Tres capas, y cada una cubre lo que la anterior no puede:
1. Structured output (providers.py): el proveedor restringe la generación al schema.
2. Pydantic (schemas.py): valida igual, porque "forzar la estructura no elimina los
   fallos" (M1L3). Un JSON truncado por max_tokens, o un proveedor que ignora parte del
   schema, siguen pasando.
3. Reintento con el error (este archivo): si la validación falla, se vuelve a pedir
   diciéndole al modelo QUÉ estuvo mal. Con temperature=0, repetir la llamada idéntica
   devolvería casi seguro la misma respuesta inválida.
"""
import logging

from pydantic import ValidationError

from src.prompts import build_messages
from src.schemas import TriageResponse

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3  # 1 intento + 2 reintentos, como max_intentos=3 en M1L3

# El schema se genera desde el modelo Pydantic: "el schema no se escribe dos veces" (M1L3).
# Si mañana TriageResponse gana un campo, el proveedor lo pide solo.
SCHEMA = TriageResponse.model_json_schema()


class InvalidTicketError(Exception):
    """El ticket no se puede procesar. No se reintenta: el problema es la entrada.

    Equivale a ConsultaInvalidaError de M1L3 (HTTP 400). main.py sale con código 2.
    """


class ContractError(Exception):
    """El modelo no cumplió el contrato en MAX_ATTEMPTS intentos.

    Equivale a ContratoInvalidoError de M1L3 (HTTP 502). main.py sale con código 1.
    """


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
        # Los errores del proveedor (ProviderError) NO se atrapan acá: el SDK ya reintentó
        # con backoff. Reintentarlos otra vez multiplicaría las llamadas (3 x 4 = 12).
        result = provider.complete(messages, SCHEMA)
        log.info(
            "intento %d/%d | %s | %.2fs | tokens in=%s out=%s",
            attempt, MAX_ATTEMPTS, result.model, result.latency_s,
            result.prompt_tokens, result.completion_tokens,
        )
        try:
            # model_validate_json convierte en ValidationError tanto el JSON roto como el
            # JSON bien formado que viola el contrato: un solo except cubre los dos casos.
            return TriageResponse.model_validate_json(result.text)
        except ValidationError as error:
            # Python borra la variable "error" al salir del except; la guardamos para el
            # mensaje final.
            last_error = error
            log.warning("intento %d/%d fuera de contrato (%s)", attempt, MAX_ATTEMPTS, error.errors()[0]["type"])
            # El error va al system prompt y no al mensaje del usuario: es una corrección a
            # las instrucciones, no un dato nuevo del cliente (M1L3). Partimos del system
            # original para no acumular los errores de intentos viejos.
            messages[0]["content"] = f"{base_system}\n\n(Tu respuesta anterior fue inválida: {error}. Corrígela.)"
    raise ContractError(f"El modelo no cumplió el contrato en {MAX_ATTEMPTS} intentos. Último error: {last_error}")
```

- [ ] **Step 4: Correr la spec y ver que pasa**

Run: `python -m tests.check_triage`
Expected: 13 líneas `OK` y al final `13/13 casos OK`.

- [ ] **Step 5: Comprobar que la spec detecta un bug**

Comentar la línea `messages[0]["content"] = ...` y correr la spec.
Expected: `10/13 casos OK`. Fallan estas tres:
- "el 2º intento lleva el aviso".
- "el aviso nombra el campo".
- "el aviso no se acumula".

Después se restaura la línea y se vuelve a correr: `13/13`.

- [ ] **Step 6: Explicar, escribir `docs/guias/1.2-validacion-y-reintento.md` y proponer el commit**

```powershell
git add src/triage.py tests/check_triage.py docs/guias/1.2-validacion-y-reintento.md
git commit -m "feat: validación con reintento y errores tipados en triage" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: CLI robusta (códigos de salida, JSON en ASCII y logging)

**Files:**
- Create: `tests/check_cli.py`
- Modify: `src/prompts.py` (agregar `available_versions` y reusarla en `load_prompt`)
- Modify: `src/main.py` (reescritura completa)
- Modify: `PLAN.md`
- Create: `docs/guias/1.3-cli-robusta.md`

**Notion, antes de explicar:**
- M1L3 → Errores tipados → De la excepción al código de estado HTTP.
- M0L2 → Manejo de excepciones; Logging.

- [ ] **Step 1: Escribir la spec `tests/check_cli.py`**

```python
"""Spec de la CLI (src/main.py) vista desde afuera, como la usaría otro programa.

Corre la CLI en un subproceso y revisa lo que ve quien la llama: código de salida, stdout
y stderr. Dos casos llaman de verdad a NVIDIA (el camino feliz y la key falsa); el resto
falla antes de llamar al modelo.

Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_cli
"""
import os
import subprocess
import sys

from pydantic import ValidationError

from src.schemas import TriageResponse

# Entorno "real": sin PYTHONIOENCODING ni PYTHONUTF8. Algunas terminales (y las
# herramientas de Claude) los traen puestos y esconden el problema de codificación de
# Windows (verificación del 2026-12-03).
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


def falla_limpio(nombre, r, codigo):
    """Un error esperado: el código de salida justo, stdout vacío y nada de traceback."""
    check(f"{nombre} -> exit {codigo}", r.returncode == codigo, r.stderr)
    check(f"{nombre} -> stdout vacío", r.stdout == b"", r.stdout)
    check(f"{nombre} -> sin traceback", b"Traceback" not in r.stderr, r.stderr)


# 1. Camino feliz (llama a NVIDIA). El ticket lleva tildes y un emoji a propósito.
r = run("Me cobraron dos veces la suscripción 😡")
check("feliz -> exit 0", r.returncode == 0, r.stderr)
check("feliz -> stdout es ASCII puro", r.stdout.isascii(), r.stdout)
check("feliz -> una sola línea", r.stdout.count(b"\n") == 1, r.stdout)
try:
    TriageResponse.model_validate_json(r.stdout)
    check("feliz -> cumple el contrato", True)
except ValidationError as error:
    check("feliz -> cumple el contrato", False, str(error).encode())
check("feliz -> stderr registra la llamada", b"tokens in=" in r.stderr, r.stderr)

# 2. Errores que se detectan ANTES de llamar al modelo -> exit 2.
falla_limpio("ticket vacío", run("   "), 2)
falla_limpio("--prompt inexistente", run("hola", "--prompt", "v9"), 2)
falla_limpio("LLM_PROVIDER inválido", run("hola", LLM_PROVIDER="foo"), 2)
# load_dotenv no pisa variables que ya existen, así que la key vacía le gana al .env.
falla_limpio("sin NVIDIA_API_KEY", run("hola", NVIDIA_API_KEY=""), 2)

# 3. Error del proveedor (llama a NVIDIA con una key falsa: 403) -> exit 1.
falla_limpio("key inválida", run("hola", NVIDIA_API_KEY="nvapi-falsa"), 1)


# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
```

- [ ] **Step 2: Correr la spec y ver que falla**

Run: `python -m tests.check_cli`
Expected: varias `FALLA` y exit 1. Como mínimo fallan:
- "feliz -> stdout es ASCII puro".
- El "exit 2" de los cuatro errores tempranos. El main.py de hoy sale con 1.
- El "sin traceback" de `--prompt` inexistente, `LLM_PROVIDER` inválido, sin
  `NVIDIA_API_KEY` y key inválida. El ticket vacío ya sale sin traceback (`sys.exit("...")`).

Anotar el número exacto para la guía, porque es el "antes".

- [ ] **Step 3: Agregar `available_versions` en `src/prompts.py` y reusarla en `load_prompt`**

Agregar antes de `load_prompt`:

```python
def available_versions() -> list[str]:
    """Versiones de prompt disponibles: los nombres de prompts/*.yaml, sin extensión."""
    return sorted(p.stem for p in PROMPTS_DIR.glob("*.yaml"))
```

En `load_prompt`, reemplazar las dos líneas del `if not path.exists():` por:

```python
    if not path.exists():
        raise FileNotFoundError(f"No existe el prompt '{version}'. Disponibles: {available_versions()}")
```

- [ ] **Step 4: Reescribir `src/main.py` completo**

```python
"""CLI de triage: recibe un ticket en texto libre e imprime el JSON del contrato.

Uso (desde la carpeta M1P1, con el .venv activado):
    python -m src.main "me cobraron dos veces la suscripción"
    python -m src.main "no puedo entrar" --prompt v1 --provider nvidia

stdout lleva SOLO el JSON, para que otro programa lo consuma con un pipe. Todo lo demás
(una línea por llamada al modelo, reintentos, errores) va a stderr con logging.

Códigos de salida (la versión CLI de los HTTP 400/502 de M1L3):
    0  OK: el JSON del contrato está en stdout.
    2  No se llamó al modelo: entrada o configuración inválida (como un 400). Reintentar
       no sirve: hay que corregir algo.
    1  Se llamó al modelo y falló: proveedor caído o contrato incumplido (como un 502).
"""
import argparse
import json
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from src.prompts import available_versions, load_prompt
from src.providers import ConfigError, NvidiaProvider, ProviderError
from src.triage import ContractError, InvalidTicketError, triage

# Ruta EXPLÍCITA a M1P1/.env: sin ruta, load_dotenv() la busca a partir del archivo que la
# llama y en algunos contextos falla (lo vimos al probar desde stdin).
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

log = logging.getLogger(__name__)

# Registro de proveedores: nombre en la CLI -> clase. Gemini (fase 3) = una línea acá.
PROVIDERS = {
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
        choices=PROVIDERS,
        default=os.getenv("LLM_PROVIDER", "nvidia"),
        help="Proveedor de LLM (default: LLM_PROVIDER en .env).",
    )
    args = parser.parse_args()
    # argparse valida choices solo en lo que llega por la línea de comandos, NO en el
    # default: un LLM_PROVIDER=foo en .env terminaba en KeyError (verificación del
    # 2026-12-03). parser.error imprime el uso y sale con 2, como cualquier error de uso.
    if args.provider not in PROVIDERS:
        parser.error(f"LLM_PROVIDER={args.provider!r} no es válido; opciones: {', '.join(PROVIDERS)}")
    return args


def main() -> int:
    # WARNING para todo e INFO solo para lo nuestro ("src") y para openai. Así se ven
    # nuestra línea por llamada y los reintentos del SDK ("Retrying request in 0.45
    # seconds"), pero no el "HTTP Request: POST ..." que la librería HTTP escribe en cada
    # llamada (M0, Logging: los niveles filtran qué se ve).
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    logging.getLogger("src").setLevel(logging.INFO)
    logging.getLogger("openai").setLevel(logging.INFO)

    args = parse_args()
    try:
        provider = PROVIDERS[args.provider]()
        response = triage(args.ticket, provider, load_prompt(args.prompt))
    except (InvalidTicketError, ConfigError) as error:
        log.error("%s", error)
        return 2
    except (ProviderError, ContractError) as error:
        log.error("%s", error)
        return 1

    # Imprimimos el modelo YA VALIDADO, no el texto crudo del LLM: sale siempre en una
    # línea, con las claves en el mismo orden y sin campos extra.
    # ensure_ascii=True es el default de json.dumps; lo escribimos para que nadie lo
    # "limpie". "ó" sale como ó: en Windows, stdout hacia un pipe o un archivo usa
    # cp1252, y las tildes llegaban corruptas y un emoji tiraba la CLI (verificación del
    # 2026-12-03). ASCII puro sobrevive a cualquier codificación, y cualquier lector de
    # JSON convierte ó de vuelta en "ó". (model_dump_json() de Pydantic NO escapa.)
    print(json.dumps(response.model_dump(), ensure_ascii=True))
    return 0


# sys.exit(main()): el número que devuelve main() pasa a ser el código de salida del
# proceso, que es lo que lee otro programa (o el runner de evals) para saber qué pasó.
if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 5: Correr la spec de la CLI y ver que pasa**

Run: `python -m tests.check_cli`
Expected: 20 líneas `OK` y al final `20/20 casos OK`.

- [ ] **Step 6: Correr todas las specs**

Run: `python -m tests.check_schemas; python -m tests.check_triage; python -m tests.check_cli`
Expected: `23/23`, `13/13` y `20/20`.

- [ ] **Step 7: Demo para la guía: el JSON sobrevive a un pipe de PowerShell, y los códigos de salida**

```powershell
python -m src.main "No me funciona nada y me cobraron dos veces la suscripción" | python -c "import json, sys; print(json.load(sys.stdin)['answer'])"
```
Expected: stderr muestra `INFO intento 1/3 | nvidia/... | ...s | tokens in=... out=...` y
stdout muestra la `answer` con las tildes intactas.

```powershell
python -m src.main "   "; $LASTEXITCODE
```
Expected: `ERROR El ticket está vacío.` y después `2`.

- [ ] **Step 8: Actualizar `PLAN.md`**

En la tabla de fases, fase 1 pasa a "Hecha (fecha)". En "Pendientes", los hallazgos 1, 2, 3 y 5
pasan a "Resuelto en la fase 1".

- [ ] **Step 9: Explicar, escribir `docs/guias/1.3-cli-robusta.md` y proponer el commit**

```powershell
git add src/main.py src/prompts.py tests/check_cli.py PLAN.md docs/guias/1.3-cli-robusta.md
git commit -m "feat: CLI con códigos de salida, JSON en ASCII y logging" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```
