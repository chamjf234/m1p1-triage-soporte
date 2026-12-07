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
