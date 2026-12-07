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

import anthropic
import httpx2  # la librería HTTP de los dos SDKs: viene instalada con ellos
import openai

# Valores falsos: crear los clientes NO llama a ninguna API, así que keys inventadas
# alcanzan. Se fijan ANTES de crear los proveedores, porque los leen en __init__.
os.environ["ANTHROPIC_API_KEY"] = "sk-ant-falsa-para-la-spec"
os.environ["ANTHROPIC_MODEL"] = "claude-haiku-5-5"
os.environ["NVIDIA_API_KEY"] = "nvapi-falsa-para-la-spec"
os.environ["NVIDIA_MODEL"] = "nvidia/modelo-de-prueba"
# El default del código, no el de tu terminal: un NVIDIA_REASONING_EFFORT de tu entorno
# cambiaría lo que prueba el caso de NVIDIA.
os.environ.pop("NVIDIA_REASONING_EFFORT", None)

try:
    from src.providers import (
        AnthropicProvider,
        ConfigError,
        NvidiaProvider,
        OutOfCredit,
        ProviderError,
        ProviderUnavailable,
    )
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
# modificó: triage.py reusa la misma lista en los reintentos con un mismo proveedor, y el
# mismo schema en todos los intentos. Al siguiente proveedor de la cadena no le pasa esa
# lista: arma una nueva (hallazgo 11 de la verificación).
ORIGINALES = copy.deepcopy((MENSAJES, SCHEMA))


class ClienteFalso:
    """Imita a los dos SDKs: client.messages.create() (anthropic) y
    client.chat.completions.create() (openai). Guarda los argumentos y devuelve `respuesta`;
    si `respuesta` es una excepción, la levanta, como haría el SDK ante un error de la API."""

    def __init__(self, respuesta):
        self.messages = self  # anthropic: client.messages.create(...)
        self.chat = SimpleNamespace(completions=self)  # openai: client.chat.completions.create(...)
        self.respuesta = respuesta
        self.recibido = None

    def create(self, **kwargs):
        self.recibido = kwargs
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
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
check(
    "nvidia: manda reasoning_effort, none por defecto (sin él, Nemotron razona y se corta)",
    pedido.get("reasoning_effort") == "none",
)
check("nvidia: el system va dentro de messages (formato OpenAI)", pedido.get("messages") == MENSAJES)
for finish_reason, esperado in [("stop", "stop"), ("length", "length"), ("content_filter", "refusal"), ("tool_calls", "other")]:
    _, r = llamar(NvidiaProvider(), respuesta_nvidia(finish_reason))
    check(f"nvidia: finish_reason {finish_reason!r} -> finish {esperado!r}", r.finish == esperado)
_, r = llamar(NvidiaProvider(), respuesta_nvidia(content=None, con_usage=False))
check("nvidia: content None -> text '' (sigue siendo un str)", r.text == "")
check("nvidia: sin usage -> tokens None (no 0: no lo sabemos)", r.prompt_tokens is None and r.completion_tokens is None)

# ---------- Errores del SDK -> errores nuestros (diseño §4) ----------
PEDIDO = httpx2.Request("POST", "https://api.ejemplo.com")


def error_http(clase, status, body=None):
    """El error que levanta el SDK cuando la API responde con ese código HTTP (y ese cuerpo)."""
    return clase(f"Error code: {status}", response=httpx2.Response(status, request=PEDIDO), body=body)


def cuerpo(tipo, codigo=None, mensaje="(texto para humanos)"):
    """El cuerpo JSON de un error de la API de Claude, con la forma de la doc de errores:
    error.type dice la categoría y error.details.error_code, si está, la causa exacta."""
    error = {"type": tipo, "message": mensaje}
    if codigo:
        error["details"] = {"error_code": codigo}
    return {"type": "error", "error": error}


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
    ("408 request timeout", error_http(anthropic.RequestTimeoutError, 408), ProviderUnavailable),
    ("409 conflict", error_http(anthropic.ConflictError, 409), ProviderUnavailable),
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
check("claude: el mensaje es el del SDK, con el proveedor delante", str(error) == "anthropic: Error code: 429")
# NVIDIA usa la misma traducción, con los errores de SU SDK (openai).
check("nvidia: sin conexión -> ProviderUnavailable", type(error_de(NvidiaProvider(), openai.APIConnectionError(request=PEDIDO))) is ProviderUnavailable)
check("nvidia: 401 key inválida -> ConfigError", type(error_de(NvidiaProvider(), error_http(openai.AuthenticationError, 401))) is ConfigError)
# Lo que no es un error de la API (acá, un typo en un parámetro) es un bug nuestro: tiene
# que salir tal cual, con traceback, y no disfrazado de ProviderUnavailable.
BUG = TypeError("create() got an unexpected keyword argument 'temperatur'")
check("claude: un error que no es de la API (bug nuestro) sale tal cual", type(error_de(claude(), BUG)) is TypeError)
check("nvidia: un error que no es de la API (bug nuestro) sale tal cual", type(error_de(NvidiaProvider(), BUG)) is TypeError)
# Los dos errores reales más comunes de NVIDIA: rate limit del tier gratuito y 403 ante una key mala.
check("nvidia: 429 rate limit -> ProviderUnavailable", type(error_de(NvidiaProvider(), error_http(openai.RateLimitError, 429))) is ProviderUnavailable)
check("nvidia: 403 (lo que NVIDIA responde a una key mala) -> ConfigError", type(error_de(NvidiaProvider(), error_http(openai.PermissionDeniedError, 403))) is ConfigError)

# ---------- Sin crédito -> OutOfCredit (diseño §4) ----------
# Para el fallback es un ProviderUnavailable más (este proveedor no atiende: se prueba el
# siguiente). main.py la distingue para salir con 2, porque esperar no carga crédito.
check("OutOfCredit es subclase de ProviderUnavailable", issubclass(OutOfCredit, ProviderUnavailable))
# Las clases y los cuerpos son los del SDK 2.17 (_error_classes.py) y la doc de errores de la API.
for nombre, error_sdk, esperado in [
    ("402 billing_error", error_http(anthropic.PaymentRequiredError, 402, cuerpo("billing_error")), OutOfCredit),
    # El tope de gasto mensual llega como 429 rate_limit_error, igual que un rate limit. Solo
    # error.details.error_code dice que esperar unos segundos no sirve.
    ("429 enforced_spend_limit_reached",
     error_http(anthropic.EnforcedSpendLimitReachedError, 429, cuerpo("rate_limit_error", "enforced_spend_limit_reached")),
     OutOfCredit),
    ("429 contract_spend_limit_reached",
     error_http(anthropic.ContractSpendLimitReachedError, 429, cuerpo("rate_limit_error", "contract_spend_limit_reached")),
     OutOfCredit),
    # Un 429 con código que SÍ es transitorio: el ramp limit pide esperar (trae retry-after).
    ("429 ramp_limit_exceeded",
     error_http(anthropic.RampLimitExceededError, 429, cuerpo("rate_limit_error", "ramp_limit_exceeded")),
     ProviderUnavailable),
    # Un código que no conocemos se trata como su type (lo pide el SDK): un 429 más.
    ("429 con un error_code desconocido",
     error_http(anthropic.RateLimitError, 429, cuerpo("rate_limit_error", "codigo_nuevo")),
     ProviderUnavailable),
    # El límite de gasto que fija la propia organización da 400 invalid_request_error SIN
    # código: por tipo y por código es igual a un pedido mal armado. Solo el mensaje lo
    # distingue, y la doc pide no comparar mensajes. Queda como ProviderError (exit 2, sin fallback).
    ("400 límite de gasto propio (sin error_code)",
     error_http(anthropic.BadRequestError, 400,
                cuerpo("invalid_request_error", mensaje="You have reached your specified API usage limits")),
     ProviderError),
]:
    check(f"claude: {nombre} -> {esperado.__name__}", type(error_de(claude(), error_sdk)) is esperado)
error = error_de(claude(), error_http(anthropic.PaymentRequiredError, 402, cuerpo("billing_error")))
check("claude: el mensaje del 402 es el del SDK, con el proveedor delante", str(error) == "anthropic: Error code: 402")
# El 402 es "Payment Required" en cualquier API: también vale para NVIDIA (SDK de openai).
check("nvidia: 402 -> OutOfCredit", type(error_de(NvidiaProvider(), error_http(openai.APIStatusError, 402))) is OutOfCredit)


# ---------- Configuración incompleta ----------
for clase, variable in [(AnthropicProvider, "ANTHROPIC_API_KEY"), (AnthropicProvider, "ANTHROPIC_MODEL"),
                        (NvidiaProvider, "NVIDIA_API_KEY"), (NvidiaProvider, "NVIDIA_MODEL")]:
    valor = os.environ.pop(variable)
    try:
        clase()
        error = None
    except Exception as e:  # otra clase cuenta como FALLA, sin cortar la spec
        error = e
    os.environ[variable] = valor  # para que no afecte a los casos que vengan después
    check(f"{clase.name}: sin {variable} -> ConfigError", type(error) is ConfigError)

# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
