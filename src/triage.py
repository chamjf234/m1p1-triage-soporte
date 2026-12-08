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

Y alrededor de todo eso, los guardrails de la fase 7 (src/guardrails.py, M1L4): antes del modelo
se redacta el ticket y se decide si pasa (permitir, marcar o bloquear); después de Pydantic, se
revisa el contenido de la respuesta. Lo que no pasa se deriva a un humano (Derivation).
"""
import logging
import time

from pydantic import ValidationError

from src.cache import key
from src.guardrails import MARKED, check_input, check_output, derivation, redact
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


class Derivation(Exception):
    """El ticket se deriva a un humano (decisión 3 de PLAN.md).

    Lleva el motivo y, ya armada, la respuesta de derivación: el JSON del contrato con category
    "other", confidence 0.0 y la acción "Derivar a un humano: <motivo>". main.py la imprime como
    cualquier respuesta y sale con código 3; el runner de evals guarda el nombre de la subclase
    como el error del caso.
    """

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason
        self.response = derivation(reason)


class InputBlocked(Derivation):
    """El guardrail de entrada bloqueó el ticket: no se llamó al modelo."""


class ModelRefusal(Derivation):
    """El modelo se negó a responder.

    No se reintenta ni se pasa al siguiente proveedor: insistir, o darle el mismo ticket a
    otro modelo, sería saltarse una barrera de seguridad.
    """


class OutputBlocked(Derivation):
    """El guardrail de salida descartó una respuesta que cumplía el contrato.

    Tampoco se reintenta ni pasa al siguiente proveedor, por lo mismo que un refusal: la
    respuesta salió así por algo del ticket, y pedirla de nuevo es apostar a que el filtro no la
    vea la próxima vez.
    """


# Lo que suma la compuerta de entrada cuando MARCA un ticket (diseño D2): el modelo lo clasifica
# igual, y el agente sabe que tiene que mirarlo antes de usar la respuesta. Reusa el motivo de la
# compuerta (MARKED) en vez de copiarlo: si cambia, la marca lo sigue, como pasa con el motivo en
# "Derivar a un humano: <motivo>" (derivation()).
MARK_ACTION = f"Revisar a mano: {MARKED}"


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


def triage(ticket: str, chain: list, prompt: dict, record=_ignore, guardrails: bool = True, cache=None) -> TriageResponse:
    """Clasifica un ticket y devuelve una respuesta que cumple el contrato.

    chain: los proveedores en orden de preferencia, como "fábricas": cualquier cosa que, al
        llamarla sin argumentos, devuelva un objeto con name, model y
        complete(messages, schema). En main.py son las clases (AnthropicProvider, NvidiaProvider).
    prompt: el dict que devuelve load_prompt(), con las claves "system" y "user".
    record: una función que recibe un dict por cada llamada al LLM (ver _triage_with). main.py
        le pasa (tarea 4) la de src/metrics.py. No debe levantar excepciones: si levanta, tapa
        el error original y corta el fallback. Por eso recorder() atrapa los errores de
        escritura (OSError).
    guardrails: con False corre sin redactar y sin las compuertas de la fase 7. Solo lo usa
        evals/adversarial.py, para medir qué hace un ataque cuando nada lo frena.
    cache: una Cache de src/cache.py, o None (el default: no se usa). Solo la pasa la CLI; el
        runner y el set adversarial miden el modelo y no la usan (fase 8, D2). Se guarda solo
        la respuesta del primer proveedor, sin fallback (D3): nunca una derivación ni la del
        respaldo. Con guardrails=False la caché guardaría y serviría respuestas sin las compuertas:
        hoy nadie combina las dos cosas (la CLI siempre usa guardrails), pero no está prohibido.

    Pasa al siguiente proveedor SOLO ante ProviderUnavailable (incluido OutOfCredit). Los
    demás errores salen tal cual, sin fallback (diseño §4): un error de configuración o un
    bug tienen que verse, y una derivación (Derivation: un bloqueo o un refusal) no se le pasa
    a otro modelo. Si se acaba la cadena, sale el error del último proveedor.
    """
    # Validar ANTES de llamar: un ticket vacío gastaría tokens en una respuesta inventada.
    if not ticket.strip():
        raise InvalidTicketError("El ticket está vacío.")

    action = "permitir"
    if guardrails:
        # Primero se redacta: la compuerta y el modelo ven el ticket sin la tarjeta ni la
        # contraseña (M1L4 -> Manejo de PII: minimizar lo que llega al modelo).
        ticket = redact(ticket)
        action, reason = check_input(ticket)
        # En el log va el motivo, nunca el ticket: M1L4 pide no registrar entradas en bruto.
        if action == "bloquear":
            log.warning("guardrail de entrada: %s", reason)
            raise InputBlocked(reason)
        if action == "marcar":
            log.warning("guardrail de entrada: %s; el modelo lo clasifica igual", reason)

    # La caché va después de la compuerta de entrada (un ticket bloqueado nunca llega acá) y
    # antes del modelo, que es lo que se quiere ahorrar.
    first, cache_key = None, None
    if cache is not None:
        # El primer proveedor se construye ya, sin llamarlo: la clave necesita su modelo. El bucle
        # de abajo lo reusa, así que se construye una sola vez.
        first = chain[0]()
        cache_key = key(ticket, prompt, first.model)
        start = time.perf_counter()
        cached = cache.get(cache_key)
        # La guardada vuelve a pasar la compuerta de salida: si las reglas se endurecieron desde
        # que se guardó, cuenta como ausente y se le pregunta al modelo. Cuesta microsegundos.
        # Se revisa sin la marca, igual que en el camino normal: la marca no la escribió el modelo.
        if cached is not None and not (guardrails and check_output(cached, ticket, prompt["system"])):
            # Un acierto también deja su línea de métricas: 0 tokens, costo 0 y cached. Así el
            # ahorro queda medido en el mismo registro. attempt queda en null: no hubo intento.
            record({"provider": first.name, "model": first.model, "attempt": None, "fallback_from": None,
                    "prompt_tokens": 0, "completion_tokens": 0, "cached": True,
                    "latency_s": round(time.perf_counter() - start, 3)})
            log.info("caché | %s | respuesta guardada, sin llamar al modelo", first.model)
            # La marca la decide la compuerta de entrada de ESTA corrida, no la de cuando se guardó:
            # si una regla de check_input cambió desde entonces, el acierto no trae una marca vieja
            # ni se queda sin la que hoy corresponde. Por eso la caché guarda la respuesta sin marca.
            if action == "marcar":
                cached.actions.append(MARK_ACTION)
            return cached

    # El Router de M1L1 es una clase; acá alcanza con este bucle (diseño §3).
    fallback_from = None  # el proveedor que cayó justo antes; None mientras no haya fallback
    for i, make_provider in enumerate(chain):
        # Cada proveedor se construye recién cuando le toca: si Claude responde, una key de
        # NVIDIA que falta no corta la CLI (hallazgo 15 de la verificación).
        # La construcción va fuera del try: si falla (hoy, solo con ConfigError, por una key que
        # falta), el error sale tal cual, sin fallback.
        provider = first if i == 0 and first is not None else make_provider()
        try:
            response = _triage_with(provider, ticket, prompt, record, fallback_from, guardrails)
        except ProviderUnavailable as error:
            if i == len(chain) - 1:
                raise  # no queda a quién pasarle el ticket: sale el error del último
            # WARNING y no ERROR (M0L2, Logging): algo falló, pero el programa sigue.
            log.warning("fallback: %s -> sigo con el siguiente proveedor de la cadena", error)
            # Las llamadas del siguiente dicen de quién vino el fallback: ni stdout ni el código
            # de salida dicen qué proveedor respondió.
            fallback_from = provider.name
            continue
        if cache is not None and i == 0:
            # i == 0: respondió el primero, sin fallback. La del respaldo no se guarda (D3): no
            # ahorra nada (NVIDIA es gratis) y es una respuesta de modo degradado. Se guarda sin la
            # marca, que se agrega abajo (y en el acierto) según lo que decida la entrada cada vez.
            cache.put(cache_key, response)
        if action == "marcar":
            # La marca va después de la compuerta de salida: es un aviso nuestro para el agente,
            # no algo que escribió el modelo.
            response.actions.append(MARK_ACTION)
        return response


def _triage_with(provider, ticket: str, prompt: dict, record, fallback_from: str | None, guardrails: bool = True) -> TriageResponse:
    """Valida y reintenta con UN proveedor, hasta MAX_ATTEMPTS intentos.

    El orden importa (diseño §3): los reintentos de contrato van acá adentro, y el fallback
    afuera. Un JSON inválido se corrige pidiéndoselo de nuevo al mismo modelo; un proveedor
    caído no se arregla insistiendo.

    Cada llamada se informa a record() con un dict: provider, model, attempt y fallback_from
    siempre; finish, los tokens y latency_s cuando el proveedor respondió (si falló, latency_s
    la mide triage); y error con el TIPO de lo que salió mal (la excepción del proveedor,
    "ModelRefusal", "ValidationError" u "OutputBlocked"), que falta cuando la respuesta se usó.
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
            # El proveedor va al log; el motivo, que el agente lee en actions, no lo necesita.
            log.warning("%s se negó a responder este ticket", result.provider)
            raise ModelRefusal("el modelo se negó a responder")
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
            # else corre solo si el try no levantó: la respuesta cumple el contrato. Falta la
            # compuerta de salida, que la consigna pone "después de validar con Pydantic".
            reason = check_output(response, ticket, prompt["system"]) if guardrails else None
            if reason:
                # Se pagó y no se usa, como una inválida: su línea de métricas dice por qué.
                record({**call, "error": "OutputBlocked"})
                log.warning("guardrail de salida: %s", reason)
                raise OutputBlocked(reason)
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
