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
            # está prendido, también gasta de este techo. Medido el 2026-12-06 con el prompt
            # v1 y 3 tickets: 344 a 457 tokens de salida con effort none, y 359 a 446 con
            # low. 1024 deja margen sin regalar: solo se cobra lo que se genera.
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
