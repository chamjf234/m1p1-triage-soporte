"""Suite de evals (M1L5): corre el dataset por el mismo pipeline que la CLI y guarda cada corrida.

Uso (desde la carpeta M1P1, con el .venv activado):
    python -m evals.runner                         # v3 con Claude: 2 corridas del holdout
    python -m evals.runner --provider nvidia --runs 1
    python -m evals.runner --prompt v1 v2          # fase 6: dos versiones, con las mismas corridas

Qué hace, en orden:
1. Lee evals/dataset.jsonl (evals/dataset.py) y se queda con un split: holdout, por defecto (D2).
2. Corre cada caso con triage(), la misma función que usa la CLI, en este mismo proceso (D1). Los
   SDK se importan una vez y no en cada caso, y los errores llegan tipados, sin leer stderr.
3. Usa UN proveedor, sin fallback (D4 del diseño): si a mitad de corrida respondiera NVIDIA, el
   score mezclaría dos modelos.
4. Corre cada versión --runs veces, 2 por defecto. Haiku 5.5 no acepta temperature, así que dos
   corridas pueden diferir, y esa diferencia es la línea de base del ruido (D4 del diseño).
5. Guarda cada corrida en evals/results/<run_id>.json: un archivo nuevo, que nunca pisa otro.
6. Al final imprime el reporte (evals/report.py).

Si el proveedor no está disponible o la configuración está mal (caído, sin crédito, key inválida),
la corrida se corta: queda guardada con los casos terminados, marcada como incompleta, y el runner
sale con 1. Un caso que el modelo no respondió bien (contrato incumplido) o que se derivó a un humano
(un refusal o un guardrail de la fase 7) es un fallo de ESE caso, y la corrida sigue.
"""
import argparse
import hashlib
import json
import logging
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from evals.dataset import DATASET_PATH, load_dataset
from evals.report import print_report
from src.main import PROVIDERS  # importar main.py también carga el .env: las keys
from src.metrics import cost_usd, prompt_hash
from src.prompts import available_versions, load_prompt
from src.providers import ConfigError, ProviderError, ProviderUnavailable
from src.triage import ContractError, Derivation, InvalidTicketError, triage

# Calculada desde este archivo, como DATASET_PATH: funciona desde cualquier carpeta.
RESULTS_DIR = Path(__file__).resolve().parent / "results"

log = logging.getLogger("evals.runner")


def run_case(case, make_provider, prompt: dict) -> dict:
    """Corre UN caso y devuelve su resultado, con cada llamada al LLM que hizo."""
    calls = []

    def record(call: dict) -> None:
        # Lo mismo que va a metrics.jsonl (fase 4): provider, model, attempt, finish, tokens,
        # latency_s y el tipo de error, más el costo de la llamada. Se guarda en el resultado del
        # caso y no en data/metrics.jsonl: ese registro es de las ejecuciones de la CLI.
        calls.append({**call, "cost_usd": cost_usd(call["model"], call.get("prompt_tokens"), call.get("completion_tokens"))})

    response, error = None, None
    try:
        # Una cadena de UN proveedor: sin fallback (D4 del diseño).
        response = triage(case.ticket, [make_provider], prompt, record)
    except (ContractError, Derivation) as failure:
        # El modelo respondió, pero no sirve, o el ticket se derivó (InputBlocked, ModelRefusal u
        # OutputBlocked): es un fallo de ESTE caso, no de la corrida. Va solo el tipo, como en las
        # métricas: lo demás está en calls. Así el reporte cuenta cada derivación aparte.
        error = type(failure).__name__
    return {
        "id": case.id,
        "split": case.split,
        "difficulty": case.difficulty,
        "ticket": case.ticket,
        "expected": case.expected_category,
        "got": response.category if response else None,
        "error": error,
        "response": response.model_dump() if response else None,  # para leer los errores, o para un juez después
        "calls": calls,
    }


def run(cases: list, provider: str, version: str, number: int, split: str, exam_sha: str, results_dir: Path) -> dict:
    """UNA corrida: todos los casos con una versión del prompt. Se guarda aunque se corte."""
    prompt = load_prompt(version)
    started = datetime.now(timezone.utc)
    meta = {
        # La fecha, la versión, el proveedor y la corrida, más 4 caracteres al azar (uuid4, como
        # request_id): dos corridas lanzadas en el mismo segundo no comparten nombre.
        "run_id": f"{started:%Y%m%dT%H%M%SZ}_{version}_{provider}_r{number}_{uuid.uuid4().hex[:4]}",
        "timestamp": started.isoformat(timespec="seconds"),
        "prompt_version": version,
        "prompt_hash": prompt_hash(prompt),  # si alguien edita el YAML en vez de crear otra versión, se nota
        "provider": provider,
        "model": None,  # lo dice la primera llamada: el modelo que de verdad respondió
        "split": split,
        "run": number,
        "exam_sha256": exam_sha,  # la huella del examen: el reporte no compara corridas de exámenes distintos
        "complete": False,
        "aborted_by": None,
    }
    results = []
    try:
        for i, case in enumerate(cases, start=1):
            result = run_case(case, PROVIDERS[provider], prompt)
            results.append(result)
            # El modelo lo dice la primera llamada que hubo. Un caso que el guardrail de entrada
            # bloqueó (fase 7) no tiene ninguna: el modelo sale del siguiente caso que sí llamó.
            if meta["model"] is None and result["calls"]:
                meta["model"] = result["calls"][0]["model"]
            log.info("%s r%d [%d/%d] %s: %s -> %s", version, number, i, len(cases), case.id,
                     result["expected"], result["got"] or result["error"])
        meta["complete"] = True
    except BaseException as error:
        # BaseException incluye Ctrl+C (KeyboardInterrupt). Se anota el tipo y el error sigue.
        meta["aborted_by"] = type(error).__name__
        raise
    finally:
        # También si la corrida se corta: queda guardada con los casos terminados, marcada como incompleta.
        path = results_dir / f"{meta['run_id']}.json"
        # "x" crea el archivo y falla si ya existe: una corrida nunca pisa a otra (M1L5 guarda con
        # "w", que sí la pisa: fila 18a del repaso).
        with open(path, "x", encoding="utf-8") as f:
            json.dump({"run": meta, "cases": results}, f, ensure_ascii=False, indent=1)
        log.info("corrida guardada en %s", path)
    return {"run": meta, "cases": results}


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Suite de evals: corre el dataset con un proveedor fijo y reporta el score.")
    parser.add_argument("--provider", default="anthropic", choices=PROVIDERS,
                        help="El proveedor de TODA la corrida, sin fallback (default: anthropic).")
    parser.add_argument("--prompt", nargs="+", default=["v3"], choices=available_versions(),
                        help="Una o más versiones de prompts/ (default: v3).")
    parser.add_argument("--runs", type=int, default=2, help="Corridas por versión (default: 2, para medir el ruido).")
    parser.add_argument("--split", default="holdout", choices=("dev", "holdout"), help="Qué casos correr (default: holdout).")
    # Las specs los usan para no tocar el dataset ni las corridas de verdad.
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH, help="Otro archivo de casos (default: evals/dataset.jsonl).")
    parser.add_argument("--results", type=Path, default=RESULTS_DIR, help="Dónde guardar las corridas (default: evals/results/).")
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs tiene que ser 1 o más")
    return args


def main(argv: list[str] | None = None) -> int:
    # WARNING para todo, e INFO para el runner (una línea por caso, sin las de cada llamada) y para los SDK.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    log.setLevel(logging.INFO)
    # Igual que main.py: los reintentos del SDK ("Retrying request ...") son INFO, y sin esto un 429
    # con Retry-After parece un cuelgue. El "HTTP Request" de httpx sigue oculto.
    for name in ("anthropic", "openai"):
        logging.getLogger(name).setLevel(logging.INFO)
    args = parse_args(argv)
    try:
        cases = [case for case in load_dataset(args.dataset) if case.split == args.split]
    except (OSError, ValueError) as error:
        log.error("%s", error)
        return 2
    if not cases:
        log.error("%s no tiene casos de %s", args.dataset, args.split)
        return 2
    # La huella del EXAMEN, no la del archivo: el id, el ticket y la etiqueta de los casos del
    # split, ordenados por id. Editar una nota, reordenar líneas o tocar un caso del otro split no
    # la cambia, así que las corridas de antes y de después se siguen comparando.
    exam = sorted([case.id, case.ticket, case.expected_category] for case in cases)
    exam_sha = hashlib.sha256(json.dumps(exam, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
    try:
        # Antes de gastar: si --results no sirve, mejor saberlo ahora que después de pagar la corrida.
        args.results.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        log.error("no se pueden guardar las corridas en %s: %s", args.results, error)
        return 2
    runs = []
    try:
        for version in args.prompt:
            for number in range(1, args.runs + 1):
                runs.append(run(cases, args.provider, version, number, args.split, exam_sha, args.results))
    except (ProviderUnavailable, ConfigError, ProviderError, InvalidTicketError) as error:
        # OutOfCredit es un ProviderUnavailable: también cae acá.
        log.error("corrida cortada por %s: %s", type(error).__name__, error)
        return 1
    print_report(runs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
