"""CLI de triage: recibe un ticket en texto libre y devuelve la respuesta del modelo.

Uso (desde la carpeta M1P1, con el .venv activado):
    python -m src.main "me cobraron dos veces la suscripción"
    python -m src.main "no puedo entrar" --prompt v1 --provider nvidia

Estado (fase 1 de PLAN.md): imprime la respuesta CRUDA del modelo, sin validar.
Pendiente:
    fase 2 -> validar con schemas.TriageResponse y reintentar si falla
    fase 3 -> fallback de Claude a NVIDIA
    fase 4 -> registrar métricas en data/metrics.jsonl
    fase 7 -> guardrails de entrada y salida

Convención: stdout lleva SOLO el resultado (otro programa lo va a consumir con un
pipe, por ejemplo `python -m src.main "..." > salida.json`), y todo lo demás
(latencia, tokens, errores) va a stderr, que se ve en la terminal pero no ensucia
la salida.
"""
import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from src.prompts import build_messages, load_prompt
from src.providers import AnthropicProvider, NvidiaProvider
from src.schemas import TriageResponse

# Cargamos .env con ruta EXPLÍCITA (M1P1/.env). Sin ruta, load_dotenv() la busca
# a partir del archivo que la llama y en algunos contextos falla (lo vimos al probar
# desde stdin). Se hace a nivel de módulo, antes de leer LLM_PROVIDER más abajo.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# Registro de proveedores: nombre en la CLI -> clase. Sumar Claude en la fase 1 fue
# una línea acá: el resto de main.py no cambió, porque solo usa complete().
PROVIDERS = {
    "anthropic": AnthropicProvider,
    "nvidia": NvidiaProvider,
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Triage de tickets de soporte de Nubbix.")
    parser.add_argument("ticket", help="Texto del ticket, entre comillas.")
    parser.add_argument("--prompt", default="v1", help="Versión de prompts/<version>.yaml (default: v1).")
    parser.add_argument(
        "--provider",
        choices=PROVIDERS,  # argparse rechaza solo cualquier valor que no esté en el dict
        # Claude es el principal (fase 1); LLM_PROVIDER en .env puede cambiarlo.
        default=os.getenv("LLM_PROVIDER", "anthropic"),
        help="Proveedor de LLM (default: LLM_PROVIDER en .env).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    # Un ticket vacío o solo con espacios no tiene sentido mandarlo al modelo:
    # costaría tokens para obtener una respuesta inventada.
    if not args.ticket.strip():
        sys.exit("El ticket está vacío.")

    prompt = load_prompt(args.prompt)
    messages = build_messages(prompt, args.ticket)
    provider = PROVIDERS[args.provider]()  # instanciamos la clase elegida

    # Provisorio (fase 2, tarea 1): pide el schema del contrato. En la tarea 4, main.py
    # llama a triage(), que además valida y reintenta.
    result = provider.complete(messages, TriageResponse.model_json_schema())

    # Datos de la llamada a stderr (fase 4: esto pasa a data/metrics.jsonl).
    print(
        f"[{result.provider}/{result.model}] {result.latency_s}s | "
        f"tokens in={result.prompt_tokens} out={result.completion_tokens} | finish={result.finish}",
        file=sys.stderr,
    )
    # Respuesta del modelo a stdout.
    print(result.text)


# Este bloque solo corre cuando se ejecuta el archivo como programa
# (python -m src.main), no cuando otro módulo lo importa (por ejemplo, el runner
# de evals importando funciones de acá).
if __name__ == "__main__":
    main()
