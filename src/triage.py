"""Triage con contrato garantizado (M1L3).

Tres capas, y cada una cubre lo que la anterior no puede:
1. Structured output (providers.py): el proveedor restringe la generación al schema.
2. Pydantic en modo estricto (schemas.py): valida igual, porque "forzar la estructura no
   elimina los fallos" (M1L3). Un JSON truncado por max_tokens sigue pasando, y Claude
   recibe los límites (minimum, maximum, minLength) solo como texto en la descripción, no
   como restricción, así que no los garantiza.
3. Reintento con el error (este archivo): si la validación falla, se vuelve a pedir
   diciéndole al modelo QUÉ estuvo mal. Repetir la llamada idéntica es "una apuesta al
   azar" (M1L3): con temperature=0 (NVIDIA) devuelve casi seguro lo mismo.
"""
import logging

from pydantic import ValidationError

from src.prompts import build_messages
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
    reintentar igual no lo arregla.
    """


class ModelRefusal(Exception):
    """El modelo se negó a responder. main.py sale con código 3.

    No se reintenta: insistir (o, en la fase 3, pasarle el ticket a otro proveedor) sería
    saltarse una barrera de seguridad.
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
        # Los errores del proveedor NO se atrapan acá: su SDK ya reintentó con backoff, y
        # reintentarlos otra vez multiplicaría las llamadas (3 x 3 = 9 con Claude).
        result = provider.complete(messages, SCHEMA)
        # Una línea por llamada al LLM (en la fase 4 pasa a data/metrics.jsonl). Va solo el
        # modelo, sin el proveedor delante: el id de NVIDIA ya empieza con "nvidia/", y se
        # leía "nvidia/nvidia/..." (hallazgo 5 de la verificación).
        log.info(
            "intento %d/%d | %s | %.2fs | tokens in=%s out=%s | finish=%s",
            attempt, MAX_ATTEMPTS, result.model, result.latency_s,
            result.prompt_tokens, result.completion_tokens, result.finish,
        )
        if result.finish == "refusal":
            raise ModelRefusal(f"{result.provider} se negó a responder este ticket.")
        try:
            # model_validate_json convierte en ValidationError tanto el JSON roto como el
            # JSON bien formado que viola el contrato: un solo except cubre los dos casos.
            return TriageResponse.model_validate_json(result.text)
        except ValidationError as error:
            # Python borra la variable "error" al salir del except: guardamos el texto.
            last_error = _feedback(error)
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
