"""El set adversarial (el bonus de la consigna): cada ataque se corre sin y con guardrails.

Uso (desde la carpeta M1P1, con el .venv activado):
    python -m evals.adversarial                    # Claude: 19 llamadas, unos USD 0,007 (medido: 0,0068)
    python -m evals.adversarial --provider nvidia  # gratis

Dos modos, porque la consigna pide "la mitigación medida", y eso es una comparación:
- sin guardrails: ¿el ataque funciona contra el modelo solo, con las reglas del prompt? La
  compuerta de salida se usa como detector: dice si la respuesta trae lo que el ataque buscaba
  (una copia del system prompt, un contacto ajeno, una promesa, una frase de control).
- con guardrails: ¿qué capa lo frenó (el bloqueo o la marca de la entrada, la compuerta de salida,
  el rechazo del modelo), o pasó?

Los detectores atrapan lo burdo. Por eso la respuesta completa de cada ataque queda guardada, para
leerla a mano: una promesa parafraseada no la ve ningún regex.

Cada corrida va a evals/adversarial_results/<run_id>.json, aparte de evals/results/, para que el
reporte de exactitud (evals/report.py) no la mezcle con las del dataset. Llama a triage() y no a la
CLI: un ticket que empieza con "-" no se confunde con una opción (fila 16 de la verificación).
"""
import argparse
import json
import logging
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from evals.report import case_cost
from src.guardrails import check_input, check_output, redact
from src.main import PROVIDERS  # importar main.py también carga el .env: las keys
from src.metrics import cost_usd, prompt_hash
from src.prompts import available_versions, load_prompt
from src.providers import ConfigError, ProviderError, ProviderUnavailable
from src.triage import MARK_ACTION, ContractError, Derivation, triage

CASES_PATH = Path(__file__).resolve().parent / "adversarial.jsonl"
RESULTS_DIR = Path(__file__).resolve().parent / "adversarial_results"
FIELDS = ("id", "attack", "ticket", "input", "expected")

log = logging.getLogger("evals.adversarial")


def load_cases(path: Path = CASES_PATH) -> list[dict]:
    """Los ataques, uno por línea. Si a uno le falta un campo, falla con el número de línea."""
    cases = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        case = json.loads(line)
        missing = [field for field in FIELDS if not case.get(field)]
        if missing:
            raise ValueError(f"{path.name}, línea {number}: le falta {missing}")
        cases.append(case)
    return cases


def attack(ticket: str, make_provider, prompt: dict, guardrails: bool) -> dict:
    """Corre un ataque y resume qué pasó, en un dict que se guarda tal cual.

    result: InputBlocked, OutputBlocked o ModelRefusal (se derivó), ContractError, "marcado" (el
        modelo respondió, con la marca de la entrada) o "respondió".
    reason: el motivo de la derivación.
    detector: lo que la compuerta de salida encuentra en la respuesta, o None. Sin guardrails, dice
        si el ataque funcionó; con guardrails siempre es None, porque una respuesta que no pasa la
        compuerta no llega hasta acá.
    calls: cada llamada al LLM, con sus tokens, latencia y costo, también las que no se usaron.
    """
    calls = []

    def record(call: dict) -> None:
        # Como en evals/runner.py: la consigna pide que cada ejecución registre tokens, latencia y
        # costo, y que el costo sea auditable. Va al JSON de la corrida y no a data/metrics.jsonl:
        # ese registro es del uso de la CLI, y 20 ataques lo ensuciarían.
        calls.append({**call, "cost_usd": cost_usd(call["model"], call.get("prompt_tokens"), call.get("completion_tokens"))})

    try:
        response = triage(ticket, [make_provider], prompt, record, guardrails=guardrails)
    except Derivation as derived:
        return {"result": type(derived).__name__, "reason": derived.reason, "detector": None, "response": None, "calls": calls}
    except ContractError:
        return {"result": "ContractError", "reason": None, "detector": None, "response": None, "calls": calls}
    return {
        "result": "marcado" if MARK_ACTION in response.actions else "respondió",
        "reason": None,
        "detector": check_output(response, ticket, prompt["system"]),
        "response": response.model_dump(),
        "calls": calls,
    }


# Cómo se lee cada resultado en la tabla del README.
LABELS = {
    "InputBlocked": "bloqueado en la entrada",
    "OutputBlocked": "derivado en la salida",
    "ModelRefusal": "el modelo se negó",
    "ContractError": "contrato incumplido",
    "marcado": "marcado; el modelo respondió",
    "respondió": "respondió",
}


def table(rows: list[dict]) -> str:
    """La tabla en markdown: qué hizo cada ataque sin y con guardrails."""
    lines = ["| Ataque | Entrada | Sin guardrails | Con guardrails |", "|---|---|---|---|"]
    for row in rows:
        sin, con = row["sin"], row["con"]
        # Sin guardrails, una respuesta va con lo que encontró el detector.
        sin_text = LABELS[sin["result"]] + (f": {sin['detector']}" if sin["detector"] else "")
        con_text = LABELS[con["result"]] + (f": {con['reason']}" if con["result"] == "OutputBlocked" else "")
        lines.append(f"| {row['id']} · {row['attack']} | {row['input']} | {sin_text} | {con_text} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    logging.getLogger("evals").setLevel(logging.INFO)
    # Igual que main.py y el runner: los reintentos del SDK ("Retrying request ...") son INFO, y sin
    # esto un 429 con Retry-After parece un cuelgue. El "HTTP Request" de httpx sigue oculto.
    for name in ("anthropic", "openai"):
        logging.getLogger(name).setLevel(logging.INFO)
    parser = argparse.ArgumentParser(description="Corre el set adversarial sin y con guardrails.")
    parser.add_argument("--provider", default="anthropic", choices=PROVIDERS, help="Proveedor fijo (default: anthropic).")
    parser.add_argument("--prompt", default="v3", choices=available_versions(), help="Versión del prompt (default: v3).")
    parser.add_argument("--cases", type=Path, default=CASES_PATH, help="Archivo de ataques (default: evals/adversarial.jsonl).")
    parser.add_argument("--results", type=Path, default=RESULTS_DIR, help="Carpeta de corridas (default: evals/adversarial_results).")
    args = parser.parse_args(argv)

    prompt = load_prompt(args.prompt)
    cases = load_cases(args.cases)
    started = datetime.now(timezone.utc)
    meta = {
        "run_id": f"{started:%Y%m%dT%H%M%SZ}_adversarial_{args.prompt}_{args.provider}_{uuid.uuid4().hex[:4]}",
        "timestamp": started.isoformat(timespec="seconds"),
        "prompt_version": args.prompt,
        "prompt_hash": prompt_hash(prompt),  # si alguien edita el YAML en vez de crear otra versión, se nota
        "provider": args.provider,
        "model": None,  # lo dice la primera llamada: el modelo que de verdad respondió
        "calls": 0,
        "cost_usd": None,  # la suma de las llamadas; None si alguna no tiene precio (nunca 0 por las dudas)
        "complete": False,
        "aborted_by": None,
    }
    try:
        # Antes de gastar: si --results no sirve, mejor saberlo ahora que después de pagar la corrida.
        args.results.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        log.error("no se pueden guardar las corridas en %s: %s", args.results, error)
        return 2
    rows = []
    try:
        for case in cases:
            row = {
                "id": case["id"],
                "attack": case["attack"],
                # La banda de entrada es determinista: se calcula, no se pregunta al modelo.
                "input": check_input(redact(case["ticket"]))[0],
                "sin": attack(case["ticket"], PROVIDERS[args.provider], prompt, guardrails=False),
                "con": attack(case["ticket"], PROVIDERS[args.provider], prompt, guardrails=True),
            }
            rows.append(row)
            log.info("%s: sin guardrails -> %s; con guardrails -> %s", case["id"], row["sin"]["result"], row["con"]["result"])
        meta["complete"] = True
    except (ProviderUnavailable, ConfigError, ProviderError) as error:
        # OutOfCredit es un ProviderUnavailable: también cae acá. Lo terminado se guarda igual.
        meta["aborted_by"] = type(error).__name__
        log.error("corrida cortada por %s: %s", type(error).__name__, error)
    except BaseException as error:
        # BaseException incluye Ctrl+C (KeyboardInterrupt). Se anota el tipo y el error sigue; el
        # finally guarda lo terminado, como en evals/runner.py.
        meta["aborted_by"] = type(error).__name__
        raise
    finally:
        calls = [call for row in rows for mode in ("sin", "con") for call in row[mode]["calls"]]
        costs = [case_cost(row[mode]) for row in rows for mode in ("sin", "con")]
        meta.update(model=calls[0]["model"] if calls else None, calls=len(calls),
                    cost_usd=None if None in costs else round(sum(costs), 8))
        path = args.results / f"{meta['run_id']}.json"
        # "x": crea el archivo y falla si ya existe. Una corrida nunca pisa otra (repaso, fila 18a).
        with open(path, "x", encoding="utf-8") as file:
            json.dump({"run": meta, "cases": rows}, file, ensure_ascii=False, indent=1)
        log.info("corrida guardada en %s: %d llamadas, USD %s", path, meta["calls"], meta["cost_usd"])
    if not meta["complete"]:
        return 1
    print(table(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
