"""CLI de triage: recibe un ticket en texto libre e imprime el JSON del contrato.

Uso (desde la carpeta M1P1, con el .venv activado):
    python -m src.main "me cobraron dos veces la suscripción"
    python -m src.main "no puedo entrar" --prompt v1 --provider nvidia
    python -m src.main -- "-hola, no puedo entrar a mi cuenta"
Si el ticket empieza con "-", se pasa "--" antes; si no, argparse puede leerlo como una opción.
Por ejemplo, "-hola..." se lee como -h: imprime la ayuda y sale con 0.

Sin --provider, la CLI recorre la cadena de LLM_PROVIDERS (.env), en orden: si un proveedor
no está disponible, pasa al siguiente. --provider X usa solo X, sin fallback.

Si el mismo ticket ya se respondió con el mismo prompt y el mismo modelo, la respuesta sale de
la caché (data/cache.json, src/cache.py) sin llamar al modelo. --no-cache la saltea.

stdout lleva SOLO el JSON, para que otro programa lo consuma con un pipe. Todo lo demás
(una línea por llamada al modelo, reintentos, fallback y errores) va a stderr, con logging.

Cada llamada al modelo suma además una línea a data/metrics.jsonl (src/metrics.py): tokens,
latencia, costo y qué pasó en ella. Las de una ejecución comparten request_id. La variable
METRICS_PATH cambia el archivo (las specs la usan para no tocar el registro real).

Códigos de salida (diseño §4; la versión CLI de los códigos HTTP de M1L3):
    0  OK: el JSON del contrato está en stdout.
    1  Ningún proveedor de la cadena estuvo disponible (caído, saturado o sin conexión):
       reintentar más tarde.
    2  Hay que corregir algo (el ticket, la configuración, el crédito, el código o el
       prompt): reintentar igual no sirve.
    3  Derivado a un humano (decisión 3 de PLAN.md): el guardrail de entrada bloqueó el
       ticket, el modelo se negó a responder, o el guardrail de salida descartó la respuesta.
       stdout trae igual el JSON del contrato, con category "other", confidence 0.0 y la
       acción "Derivar a un humano: <motivo>".
Si hubo fallback, el código es el del último error.
"""
import argparse
import json
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from src.cache import Cache
from src.metrics import recorder
from src.prompts import available_versions, load_prompt
from src.providers import (
    AnthropicProvider,
    ConfigError,
    NvidiaProvider,
    OutOfCredit,
    ProviderError,
    ProviderUnavailable,
)
from src.triage import ContractError, Derivation, InvalidTicketError, triage

# Cargamos .env con ruta EXPLÍCITA (M1P1/.env). Sin ruta, load_dotenv() la busca
# a partir del archivo que la llama y en algunos contextos falla (lo vimos al probar
# desde stdin). Se hace a nivel de módulo, antes de leer LLM_PROVIDERS más abajo.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# Nombre fijo y no __name__: con "python -m src.main", __name__ vale "__main__" y el logger
# quedaría fuera de "src", que es el que main() sube a INFO.
log = logging.getLogger("src.main")

# Registro de proveedores: nombre (en --provider y en LLM_PROVIDERS) -> clase. Sumar Claude en la fase 1 fue
# una línea acá: el resto de main.py no cambió. main.py le pasa la clase a triage(), que la
# construye cuando le toca y usa name, model y complete().
PROVIDERS = {
    "anthropic": AnthropicProvider,
    "nvidia": NvidiaProvider,
}

# La cadena por defecto (diseño §5): Claude es el principal y NVIDIA el respaldo.
DEFAULT_CHAIN = "anthropic,nvidia"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Triage de tickets de soporte de Nubbix.")
    parser.add_argument("ticket", help="Texto del ticket, entre comillas.")
    parser.add_argument(
        "--prompt",
        default="v3",
        choices=available_versions(),  # --prompt v9 -> error de uso claro, sin traceback
        help="Versión de prompts/<version>.yaml (default: v3).",
    )
    parser.add_argument(
        "--provider",
        choices=PROVIDERS,  # argparse rechaza cualquier valor de la línea de comandos que no esté en el dict
        help="Usa SOLO este proveedor, sin fallback (para depurar y para las evals). "
        f"Sin --provider se recorre la cadena de LLM_PROVIDERS (default: {DEFAULT_CHAIN}).",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="No lee ni guarda en la caché (data/cache.json): siempre le pregunta al modelo.",
    )
    args = parser.parse_args()
    if args.provider:
        # --provider gana sobre el .env y deja la cadena en un solo proveedor (diseño §5):
        # una corrida de evals no puede mezclar dos modelos (D4).
        args.chain = [args.provider]
    else:
        # Todo lo que viene de .env llega como texto (M0L2, Variables de entorno): la cadena
        # es "anthropic,nvidia" y la partimos por las comas. Vacía cuenta como no definida.
        args.chain = [name.strip() for name in (os.getenv("LLM_PROVIDERS") or DEFAULT_CHAIN).split(",")]
        # argparse no valida variables de entorno: un nombre desconocido terminaría en un
        # KeyError, como pasaba con LLM_PROVIDER (hallazgo 2 de la verificación). parser.error
        # imprime el uso y sale con 2, como cualquier error de uso.
        unknown = [name for name in args.chain if name not in PROVIDERS]
        if unknown:
            parser.error(f"LLM_PROVIDERS tiene proveedores desconocidos {unknown}; opciones: {', '.join(PROVIDERS)}")
    return args


def main() -> int:
    # WARNING para todo, e INFO solo para lo nuestro ("src") y para los dos SDKs. Así se
    # ven nuestra línea por llamada y los reintentos del SDK ("Retrying request to ... in
    # 0.45 seconds"), pero no el "HTTP Request: POST ..." que la librería HTTP escribe en
    # cada llamada (M0L2, Logging: los niveles filtran qué se ve).
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    for name in ("src", "anthropic", "openai"):
        logging.getLogger(name).setLevel(logging.INFO)

    args = parse_args()
    # Pasamos las CLASES, no proveedores ya construidos: triage() construye cada uno recién
    # cuando le toca (hallazgo 15 de la verificación).
    chain = [PROVIDERS[name] for name in args.chain]
    # Cada error tipado sale con su código (tabla en el docstring). Un error que no está
    # acá es un bug, y conviene que termine con traceback: es lo que hay que mirar.
    # Las subclases van antes que su base: un except atrapa también a las subclases, y gana
    # el primero que coincide. Con OutOfCredit abajo de ProviderUnavailable, saldría con 1
    # ("reintentar más tarde"), y esperar no carga crédito.
    code = 0
    try:
        prompt = load_prompt(args.prompt)
        # Un recorder por ejecución: todas sus líneas de métricas comparten request_id. La
        # versión es la que eligió --prompt, el nombre del archivo: no depende de que alguien
        # se acuerde de actualizar el campo version del YAML.
        # La caché es el extra credit de la fase 8 (src/cache.py). Solo la CLI la usa: el runner
        # y el set adversarial llaman a triage() sin ella, porque miden el modelo (D2).
        cache = None if args.no_cache else Cache()
        response = triage(args.ticket, chain, prompt, recorder(args.prompt, prompt), cache=cache)
    except Derivation as derived:
        # Decisión 3 de PLAN.md: un ticket derivado también imprime el JSON del contrato, y el
        # código 3 avisa que no es una clasificación. Así quien consume nunca se queda sin JSON,
        # y un programa distingue la derivación por el código, sin leer texto. El motivo ya lo
        # registró triage(), donde se decidió.
        response, code = derived.response, 3
    except OutOfCredit as error:
        # Prefijo fijo: con un 402, NVIDIA solo dice "Error code: 402". main() ya sabe la causa
        # (sin crédito o tope de gasto) y la dice, en vez de depender del texto del proveedor.
        log.error("sin crédito o tope de gasto: %s", error)
        return 2
    except ProviderUnavailable as error:
        log.error("%s", error)
        return 1
    except (InvalidTicketError, ConfigError, ProviderError, ContractError) as error:
        log.error("%s", error)
        return 2

    # Imprimimos el modelo YA VALIDADO, no el texto crudo del LLM: sale siempre en una
    # línea, con las claves en el mismo orden y sin campos extra.
    # ensure_ascii=True es el default de json.dumps; lo escribimos para que nadie lo
    # "limpie". "ó" sale como \u00f3: en Windows, stdout hacia un pipe o un archivo usa
    # cp1252, y las tildes llegaban corruptas y un emoji tiraba la CLI (hallazgo 1 de la
    # verificación). ASCII puro sobrevive a cualquier codificación, y cualquier lector de
    # JSON convierte \u00f3 de vuelta en "ó". (model_dump_json() de Pydantic NO escapa.)
    print(json.dumps(response.model_dump(), ensure_ascii=True))
    return code


# sys.exit(main()): el número que devuelve main() pasa a ser el código de salida del
# proceso, que es lo que lee otro programa (o el runner de evals) para saber qué pasó.
if __name__ == "__main__":
    sys.exit(main())
