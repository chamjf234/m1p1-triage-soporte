"""Triage con contrato garantizado (M1L3) y fallback entre proveedores (M1L1).

Cuatro capas, y cada una cubre lo que la anterior no puede:
1. Structured output (providers.py): el proveedor restringe la generación al schema.
2. Pydantic en modo estricto (schemas.py): valida igual, porque "forzar la estructura no
   elimina los fallos" (M1L3). Un JSON truncado por max_tokens sigue pasando, y Claude
   recibe los límites (minimum, maximum, minLength) solo como texto en la descripción, no
   como restricción, así que no los garantiza.
3. Reintento con el error (_triage_with): si la validación falla, se vuelve a pedir
   diciéndole al modelo QUÉ estuvo mal. Repetir la llamada idéntica es "una apuesta al
   azar" (M1L3): con temperature=0 (NVIDIA) devuelve casi seguro lo mismo.
4. Fallback (triage): si un proveedor no está disponible, se prueba el siguiente de la
   cadena (M1L1, Patrón de Router con fallback).

Además, cada llamada al LLM se informa a record() (fase 4): una por intento, también las que
fallan, con lo que pasó en ella. main.py le pasa (tarea 4) la función que la escribe en
data/metrics.jsonl (src/metrics.py); triage no sabe que existe un archivo.
"""
import logging
import time

from pydantic import ValidationError

from src.prompts import build_messages
from src.providers import ProviderUnavailable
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
    reintentar igual no lo arregla. Tampoco se pasa al siguiente proveedor: no es un
    problema de disponibilidad.
    """


class ModelRefusal(Exception):
    """El modelo se negó a responder. main.py sale con código 3.

    No se reintenta ni se pasa al siguiente proveedor: insistir, o darle el mismo ticket a
    otro modelo, sería saltarse una barrera de seguridad.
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


def _ignore(call: dict) -> None:
    """El record por defecto: no registra nada. Lo usan las specs que no miran las métricas."""


def triage(ticket: str, chain: list, prompt: dict, record=_ignore) -> TriageResponse:
    """Clasifica un ticket y devuelve una respuesta que cumple el contrato.

    chain: los proveedores en orden de preferencia, como "fábricas": cualquier cosa que, al
        llamarla sin argumentos, devuelva un objeto con name, model y
        complete(messages, schema). En main.py son las clases (AnthropicProvider, NvidiaProvider).
    prompt: el dict que devuelve load_prompt(), con las claves "system" y "user".
    record: una función que recibe un dict por cada llamada al LLM (ver _triage_with). main.py
        le pasa (tarea 4) la de src/metrics.py. No debe levantar excepciones: si levanta, tapa
        el error original y corta el fallback. Por eso recorder() atrapa los errores de
        escritura (OSError).

    Pasa al siguiente proveedor SOLO ante ProviderUnavailable (incluido OutOfCredit). Los
    demás errores salen tal cual, sin fallback (diseño §4): un error de configuración o un
    bug tienen que verse, y un refusal no se le pasa a otro modelo. Si se acaba la cadena,
    sale el error del último proveedor.
    """
    # Validar ANTES de llamar: un ticket vacío gastaría tokens en una respuesta inventada.
    if not ticket.strip():
        raise InvalidTicketError("El ticket está vacío.")

    # El Router de M1L1 es una clase; acá alcanza con este bucle (diseño §3).
    fallback_from = None  # el proveedor que cayó justo antes; None mientras no haya fallback
    for i, make_provider in enumerate(chain):
        # Cada proveedor se construye recién cuando le toca: si Claude responde, una key de
        # NVIDIA que falta no corta la CLI (hallazgo 15 de la verificación).
        # La construcción va fuera del try: si falla (hoy, solo con ConfigError, por una key que
        # falta), el error sale tal cual, sin fallback.
        provider = make_provider()
        try:
            return _triage_with(provider, ticket, prompt, record, fallback_from)
        except ProviderUnavailable as error:
            if i == len(chain) - 1:
                raise  # no queda a quién pasarle el ticket: sale el error del último
            # WARNING y no ERROR (M0L2, Logging): algo falló, pero el programa sigue.
            log.warning("fallback: %s -> sigo con el siguiente proveedor de la cadena", error)
            # Las llamadas del siguiente dicen de quién vino el fallback: ni stdout ni el código
            # de salida dicen qué proveedor respondió.
            fallback_from = provider.name


def _triage_with(provider, ticket: str, prompt: dict, record, fallback_from: str | None) -> TriageResponse:
    """Valida y reintenta con UN proveedor, hasta MAX_ATTEMPTS intentos.

    El orden importa (diseño §3): los reintentos de contrato van acá adentro, y el fallback
    afuera. Un JSON inválido se corrige pidiéndoselo de nuevo al mismo modelo; un proveedor
    caído no se arregla insistiendo.

    Cada llamada se informa a record() con un dict: provider, model, attempt y fallback_from
    siempre; finish, los tokens y latency_s cuando el proveedor respondió (si falló, latency_s
    la mide triage); y error con el TIPO de lo que salió mal (la excepción del proveedor,
    "ModelRefusal" o "ValidationError"), que falta cuando la respuesta se usó.
    """
    # Los mensajes se arman acá, y no en triage(): el reintento modifica messages[0], y así
    # el siguiente proveedor de la cadena empieza con el prompt original, sin la corrección
    # de un intento de otro modelo (hallazgo 11 de la verificación).
    messages = build_messages(prompt, ticket)
    base_system = messages[0]["content"]
    for attempt in range(1, MAX_ATTEMPTS + 1):
        # Lo que se sabe de la llamada antes de hacerla: va a sus métricas, responda o falle.
        call = {"provider": provider.name, "model": provider.model, "attempt": attempt, "fallback_from": fallback_from}
        start = time.perf_counter()
        try:
            result = provider.complete(messages, SCHEMA)
        except Exception as error:
            # Los errores del proveedor NO se reintentan acá: su SDK ya reintentó con backoff, y
            # reintentarlos otra vez multiplicaría las llamadas (3 x 3 = 9 con Claude). Pero una
            # llamada que falla también cuenta: pudo tardar (esos reintentos) y explica el
            # fallback. Se registra y el error sigue su camino, sin cambios (raise solo).
            # Del error va solo el TIPO: la causa de un error del SDK de Anthropic trae la key en
            # sus headers (hallazgo 13), y metrics.jsonl se sube a un repo público.
            record({**call, "error": type(error).__name__, "latency_s": round(time.perf_counter() - start, 3)})
            raise
        call.update(finish=result.finish, prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens, latency_s=result.latency_s)
        # La misma llamada, en una línea de stderr para leer en la terminal. Va solo el modelo,
        # sin el proveedor delante: el id de NVIDIA ya empieza con "nvidia/", y se leía
        # "nvidia/nvidia/..." (hallazgo 5 de la verificación).
        log.info(
            "intento %d/%d | %s | %.2fs | tokens in=%s out=%s | finish=%s",
            attempt, MAX_ATTEMPTS, result.model, result.latency_s,
            result.prompt_tokens, result.completion_tokens, result.finish,
        )
        if result.finish == "refusal":
            record({**call, "error": "ModelRefusal"})
            raise ModelRefusal(f"{result.provider} se negó a responder este ticket.")
        try:
            # model_validate_json convierte en ValidationError tanto el JSON roto como el
            # JSON bien formado que viola el contrato: un solo except cubre los dos casos.
            response = TriageResponse.model_validate_json(result.text)
        except ValidationError as error:
            # Python borra la variable "error" al salir del except: guardamos el texto.
            last_error = _feedback(error)
            # Esta llamada se pagó y no se usa: el error dice por qué (también en el último
            # intento, que termina en ContractError).
            record({**call, "error": "ValidationError"})
        else:
            # else corre solo si el try no levantó: esta es la respuesta que se usa.
            record(call)
            return response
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
