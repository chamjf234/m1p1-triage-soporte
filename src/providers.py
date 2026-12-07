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
import openai
from openai import OpenAI


class ProviderUnavailable(Exception):
    """Este proveedor no puede atender el pedido, pero otro podría: sin conexión, timeout,
    408, 409, 429 o 5xx, y su SDK ya se rindió (reintentó con backoff, o la API le indicó no
    reintentar o esperar demasiado). Casi siempre es transitorio: más tarde puede andar, y
    main.py sale con código 1. La excepción es su subclase OutOfCredit: esperar no la arregla."""


class OutOfCredit(ProviderUnavailable):
    """El proveedor no atiende porque se acabó el crédito o se llegó al tope de gasto del
    tier o del contrato (un 429 con error_code; el límite que fija la propia organización
    llega como 400 sin código y queda como ProviderError).

    Es subclase de ProviderUnavailable porque, para el fallback, es lo mismo: este proveedor
    no puede atender, y en la tarea 2 triage.py va a probar el siguiente proveedor de la
    cadena. Para quien llama no: esperar no carga crédito. Por eso main.py la atrapa ANTES
    que a su clase base y sale con código 2."""


class ConfigError(Exception):
    """Falta configuración en .env, o la API rechazó la key (401 o 403). Hay que corregir
    algo: ni reintentar ni cambiar de proveedor lo arregla. main.py sale con código 2."""


class ProviderError(Exception):
    """La API rechazó el pedido (400, 404, 413, 422...): la request está mal armada (un bug
    nuestro) o pide algo que no existe, como un modelo mal escrito en .env. Otro proveedor
    tampoco lo arreglaría. main.py sale con código 2."""


# error.details.error_code que dicen "sin crédito" aunque el status sea 429, el mismo de un
# rate limit (doc de errores de la API y SDK 2.17, _error_classes.py). No es cualquier
# código: ramp_limit_exceeded también llega con 429, y ese sí se arregla esperando.
SPEND_LIMIT_CODES = ("enforced_spend_limit_reached", "contract_spend_limit_reached")


def _translate(error: Exception, provider: str) -> Exception:
    """Traduce un error de cualquiera de los dos SDKs a uno nuestro (diseño §4).

    Sirve para los dos porque comparten la forma: un error HTTP trae status_code, y uno de
    conexión o de timeout no trae ninguno. Así main.py atrapa nuestras clases y no
    depende de anthropic ni de openai.
    """
    status = getattr(error, "status_code", None)
    message = f"{provider}: {error}"
    # El crédito va primero, porque el status solo no alcanza: el tope de gasto mensual es un
    # 429, como un rate limit, y lo distingue el error_code del cuerpo (el SDK de anthropic lo
    # deja en error.error_code; los errores de openai no tienen ese atributo). 402 es "Payment
    # Required" en cualquier API (en la de Claude, error.type billing_error).
    if status == 402 or getattr(error, "error_code", None) in SPEND_LIMIT_CODES:
        return OutOfCredit(message)
    # Son los mismos casos que reintentan los dos SDKs: si el error llegó hasta acá, el SDK
    # ya se rindió.
    if status is None or status in (408, 409, 429) or status >= 500:
        return ProviderUnavailable(message)
    if status in (401, 403):
        return ConfigError(message)
    return ProviderError(message)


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
            raise ConfigError("Faltan ANTHROPIC_API_KEY o ANTHROPIC_MODEL en .env (ver .env.example)")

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
        try:
            response = self.client.messages.create(**kwargs)
        except anthropic.APIError as error:
            # "from error" marca al error del SDK como la causa directa (__cause__). Sin "from",
            # Python igual lo encadena (__context__), pero el traceback diría "During handling...
            # another exception occurred", como si el except hubiera fallado.
            raise _translate(error, self.name) from error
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
            raise ConfigError("Faltan NVIDIA_API_KEY o NVIDIA_MODEL en .env (ver .env.example)")

        # max_retries: el SDK de openai YA trae reintentos con backoff exponencial para
        # errores transitorios (conexión, 408, 409, 429 rate limit, 5xx) y respeta el header
        # Retry-After. Es lo que vimos en M1L1, ya implementado; no lo reescribimos.
        # Subimos de 2 (el default) a 3 porque el tier gratuito de NVIDIA limita seguido.
        # timeout: sin él, una llamada colgada bloquearía la CLI indefinidamente.
        self.client = OpenAI(base_url=self.BASE_URL, api_key=api_key, max_retries=3, timeout=60)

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
