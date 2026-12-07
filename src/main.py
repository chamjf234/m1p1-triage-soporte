"""CLI de triage: recibe un ticket en texto libre e imprime el JSON del contrato.

Uso (desde la carpeta M1P1, con el .venv activado):
    python -m src.main "me cobraron dos veces la suscripción"
    python -m src.main "no puedo entrar" --prompt v1 --provider nvidia
    python -m src.main -- "-hola, no puedo entrar a mi cuenta"
Si el ticket empieza con "-", se pasa "--" antes; si no, argparse puede leerlo como una opción.
Por ejemplo, "-hola..." se lee como -h: imprime la ayuda y sale con 0.

stdout lleva SOLO el JSON, para que otro programa lo consuma con un pipe. Todo lo demás
(una línea por llamada al modelo, reintentos y errores) va a stderr, con logging.

Códigos de salida (diseño §4; la versión CLI de los códigos HTTP de M1L3):
    0  OK: el JSON del contrato está en stdout.
    1  El proveedor no estuvo disponible (caído, saturado o sin conexión): reintentar
       más tarde.
    2  Hay que corregir algo (el ticket, la configuración, el crédito, el código o el
       prompt): reintentar igual no sirve.
    3  El modelo se negó a responder: derivar el ticket a un humano.

Pendiente:
    fase 3 -> fallback de Claude a NVIDIA
    fase 4 -> registrar métricas en data/metrics.jsonl
    fase 7 -> guardrails de entrada y salida
"""
import argparse
import json
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from src.prompts import available_versions, load_prompt
from src.providers import (
    AnthropicProvider,
    ConfigError,
    NvidiaProvider,
    OutOfCredit,
    ProviderError,
    ProviderUnavailable,
)
from src.triage import ContractError, InvalidTicketError, ModelRefusal, triage

# Cargamos .env con ruta EXPLÍCITA (M1P1/.env). Sin ruta, load_dotenv() la busca
# a partir del archivo que la llama y en algunos contextos falla (lo vimos al probar
# desde stdin). Se hace a nivel de módulo, antes de leer LLM_PROVIDER más abajo.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# Nombre fijo y no __name__: con "python -m src.main", __name__ vale "__main__" y el logger
# quedaría fuera de "src", que es el que main() sube a INFO.
log = logging.getLogger("src.main")

# Registro de proveedores: nombre en la CLI -> clase. Sumar Claude en la fase 1 fue
# una línea acá: el resto de main.py no cambió. main.py le pasa la clase a triage(), que la
# construye cuando le toca y solo usa complete().
PROVIDERS = {
    "anthropic": AnthropicProvider,
    "nvidia": NvidiaProvider,
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Triage de tickets de soporte de Nubbix.")
    parser.add_argument("ticket", help="Texto del ticket, entre comillas.")
    parser.add_argument(
        "--prompt",
        default="v1",
        choices=available_versions(),  # --prompt v9 -> error de uso claro, sin traceback
        help="Versión de prompts/<version>.yaml (default: v1).",
    )
    parser.add_argument(
        "--provider",
        choices=PROVIDERS,  # argparse rechaza cualquier valor de la línea de comandos que no esté en el dict
        # Claude es el principal (fase 1); LLM_PROVIDER en .env puede cambiarlo.
        default=os.getenv("LLM_PROVIDER", "anthropic"),
        help="Proveedor de LLM (default: LLM_PROVIDER en .env).",
    )
    args = parser.parse_args()
    # argparse valida choices solo en lo que llega por la línea de comandos, NO en el
    # default: un LLM_PROVIDER=foo en .env terminaba en KeyError (hallazgo 2 de la
    # verificación). parser.error imprime el uso y sale con 2, como cualquier error de uso.
    if args.provider not in PROVIDERS:
        parser.error(f"LLM_PROVIDER={args.provider!r} no es válido; opciones: {', '.join(PROVIDERS)}")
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
    # Cada error tipado sale con su código (tabla en el docstring). Un error que no está
    # acá es un bug, y conviene que termine con traceback: es lo que hay que mirar.
    # Las subclases van antes que su base: un except atrapa también a las subclases, y gana
    # el primero que coincide. Con OutOfCredit abajo de ProviderUnavailable, saldría con 1
    # ("reintentar más tarde"), y esperar no carga crédito.
    try:
        # Provisorio hasta la tarea 3: una cadena de un solo proveedor, sin fallback. Va la
        # CLASE, no el proveedor ya construido: triage() lo construye cuando le toca.
        response = triage(args.ticket, [PROVIDERS[args.provider]], load_prompt(args.prompt))
    except OutOfCredit as error:
        log.error("%s", error)
        return 2
    except ProviderUnavailable as error:
        log.error("%s", error)
        return 1
    except ModelRefusal as error:
        log.error("%s", error)
        return 3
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
    return 0


# sys.exit(main()): el número que devuelve main() pasa a ser el código de salida del
# proceso, que es lo que lee otro programa (o el runner de evals) para saber qué pasó.
if __name__ == "__main__":
    sys.exit(main())
