"""Clientes de LLM (M1L1).

Paso 2: un solo proveedor (NVIDIA). En el paso 5 se suma Gemini con el MISMO método
complete(messages) -> LLMResult, y main.py no se va a enterar de cuál está usando.
Eso es la inversión de dependencias (la D de SOLID, M0): main.py depende de "algo
que responde complete()", no de NVIDIA ni de Gemini.
"""
import os
import time
from dataclasses import dataclass

from openai import OpenAI


@dataclass
class LLMResult:
    """Lo que devuelve cualquier proveedor, en un formato común.

    ¿Por qué no devolver directamente la respuesta del SDK? Porque cada SDK la estructura
    distinto (OpenAI: r.choices[0].message.content y r.usage.prompt_tokens; Gemini usa
    otros nombres). Traducirla acá, en un solo lugar, evita que main.py y metrics.py
    tengan que conocer los detalles de cada proveedor.
    """

    text: str                      # respuesta cruda del modelo (todavía sin validar)
    provider: str                  # "nvidia", "gemini"... para el log de métricas
    model: str                     # id exacto del modelo: el costo depende de él
    prompt_tokens: int | None      # tokens de entrada; None si el proveedor no los informó
    completion_tokens: int | None  # tokens de salida
    latency_s: float               # segundos que tardó la llamada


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
        # es casi 6 veces el costo, 5 s de latencia y, con max_tokens=600, JSON truncado
        # (finish_reason="length"). Para triage en 4 categorías lo apagamos ("none").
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
