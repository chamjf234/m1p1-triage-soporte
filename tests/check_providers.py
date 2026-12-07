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
