"""El reporte de las corridas de evals (M1L5 → Exact match vs LLM-as-judge; Umbrales y regresiones).

Lee corridas ya guardadas: no llama al modelo ni gasta nada. Para cada corrida imprime:
- la exactitud global y por categoría, cada una con su intervalo de confianza;
- las categorías bajo el umbral;
- "categoría incorrecta" separada de "sin respuesta válida" (fila 18e del repaso);
- la latencia (p50 y p95) y el costo, total y por acierto.
Si hay varias corridas completas, las compara, solo dentro del mismo examen (el mismo dataset y el
mismo split):
- dos corridas de la misma configuración (el mismo prompt, con su hash, y el mismo modelo) miden
  el ruido;
- dos configuraciones que difieren en UNA cosa, el prompt o el modelo, dicen qué casos se
  arreglaron y cuáles se rompieron.

Uso (desde la carpeta M1P1, con el .venv activado):
    python -m evals.report evals/results/<run_id>.json [otra.json ...]
    python -m evals.report "evals/results/*.json"
El runner (evals/runner.py, tarea 3) lo llama solo al terminar.

Una corrida es un JSON con dos claves, en el formato que escribe el runner:
- "run": de qué es la corrida. Trae prompt_version, prompt_hash, provider, model, split, run (el
  número de corrida), timestamp (en UTC), exam_sha256, complete y aborted_by. exam_sha256 es la
  huella del examen: el id, el ticket y la etiqueta de los casos del split. Editar una nota o un
  caso de otro split no la cambia.
- "cases": un resultado por caso. Trae id, difficulty, expected, got (la categoría que respondió
  el modelo, o null si no dio una respuesta válida), error (el tipo, cuando no la dio) y calls
  (cada llamada al LLM del caso, con latency_s y cost_usd).
"""
import argparse
import glob
import itertools
import json
import math
import statistics
import sys
from pathlib import Path

from evals.dataset import DIFFICULTIES
from src.schemas import CATEGORIES

# D4 de la fase 5: el umbral de M1L5, fijado ANTES de correr nada, y usado como alerta, no como
# veredicto. Con 8 casos por categoría, 5/8 queda abajo y 6/8 pasa: un solo caso cambia el
# resultado (fila 21 del repaso). Por eso cada porcentaje va con su intervalo.
THRESHOLD = 0.70

Z = 1.96  # el cuantil de la normal para un intervalo del 95%


def wilson(k: int, n: int) -> tuple[float, float]:
    """Intervalo de confianza del 95% para k aciertos en n casos (el de Wilson).

    El intervalo "de libro", p ± z·sqrt(p(1-p)/n), falla justo con n chico. Con 8/8 da [1, 1],
    como si 8 aciertos probaran un 100%, y cerca de 0 o de n se sale de [0, 1]. Wilson no.
    """
    p = k / n
    den = 1 + Z**2 / n
    center = (p + Z**2 / (2 * n)) / den
    half = Z * math.sqrt(p * (1 - p) / n + Z**2 / (4 * n**2)) / den
    # max y min solo limpian el ruido de los float: con 5/5, center + half da 1.0000000000000002.
    return max(0.0, center - half), min(1.0, center + half)


def mcnemar(fixed: int, broken: int) -> float:
    """El p de McNemar exacto, de dos colas, para dos corridas sobre los MISMOS casos.

    Solo cuentan los casos que cambiaron: fixed (mal en la primera y bien en la segunda) y broken
    (al revés). Si las dos fueran igual de buenas, cada cambio sería una moneda al aire, y el p dice
    qué tan raro sería ver una división tan despareja. Con 6 arreglos y 0 roturas: 2 × 0,5^6 = 0,031.
    """
    n = fixed + broken
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(fixed, broken) + 1)) / 2**n
    return min(1.0, 2 * tail)  # con las dos colas, la cuenta puede pasar de 1


def p50_p95(values: list[float]) -> tuple[float, float]:
    """La mediana y el percentil 95, con interpolación lineal (como el default de np.percentile).

    Se reporta el p95 y no solo la media: un fallback o un reintento tardan mucho más, y la media
    los esconde (fila 18b del repaso).
    """
    if len(values) == 1:
        return values[0], values[0]  # quantiles() pide al menos dos valores
    cuts = statistics.quantiles(values, n=20, method="inclusive")  # 19 cortes: 5%, 10%, ..., 95%
    return cuts[9], cuts[18]


def correct(case: dict) -> bool:
    """Exact match (M1L5): category es una salida cerrada, así que coincide o no coincide."""
    return case["got"] == case["expected"]


def case_cost(case: dict) -> float | None:
    """Lo que costó el caso: la suma de sus llamadas, o None si alguna no tiene costo conocido."""
    costs = [call["cost_usd"] for call in case["calls"]]
    return None if None in costs else sum(costs)


def summarize(run: dict) -> dict:
    """Los números de UNA corrida."""
    cases = run["cases"]
    by_category, by_difficulty = {}, {}
    for case in cases:
        for group, key in ((by_category, case["expected"]), (by_difficulty, case["difficulty"])):
            hits, total = group.get(key, (0, 0))
            group[key] = (hits + correct(case), total + 1)
    costs = [case_cost(case) for case in cases]
    known = [cost for cost in costs if cost is not None]
    return {
        "n": len(cases),
        "hits": sum(correct(case) for case in cases),
        "by_category": by_category,
        "by_difficulty": by_difficulty,
        "below_threshold": [cat for cat, (k, n) in by_category.items() if k / n < THRESHOLD],
        # Dos fallos distintos, que se arreglan en lugares distintos: una categoría equivocada se
        # arregla en las definiciones o en los ejemplos del prompt; una respuesta que no cumple el
        # contrato, en el formato, el schema o max_tokens (fila 18e del repaso).
        "valid": sum(case["got"] is not None for case in cases),
        "wrong_category": sum(case["got"] is not None and not correct(case) for case in cases),
        "errors": {error: sum(case["error"] == error for case in cases)
                   for error in sorted({case["error"] for case in cases if case["error"]})},
        "latency": p50_p95([sum(call["latency_s"] for call in case["calls"]) for case in cases]) if cases else None,
        "cost": sum(known),
        "cost_unknown": len(costs) - len(known),
        "calls_per_case": sum(len(case["calls"]) for case in cases) / len(cases) if cases else 0.0,
    }


def compare(a: dict, b: dict) -> dict:
    """Qué cambió entre dos corridas. Los casos se emparejan por id, no por posición."""
    before = {case["id"]: case for case in a["cases"]}
    # Ordenados por id: el reporte sale igual aunque la segunda corrida traiga otro orden.
    pairs = sorted(((before[case["id"]], case) for case in b["cases"] if case["id"] in before), key=lambda pair: pair[1]["id"])
    return {
        "n": len(pairs),
        "fixed": [new["id"] for old, new in pairs if not correct(old) and correct(new)],
        "broken": [new["id"] for old, new in pairs if correct(old) and not correct(new)],
        "changed": [(new["id"], old["got"], new["got"]) for old, new in pairs if old["got"] != new["got"]],
    }


def _share(k: int, n: int) -> str:
    low, high = wilson(k, n)
    return f"{k}/{n} = {100 * k / n:.1f}% (IC 95%: {100 * low:.1f}% a {100 * high:.1f}%)"


def format_run(run: dict) -> str:
    """El bloque de texto de una corrida."""
    meta, s = run["run"], summarize(run)
    # El modelo identifica al proveedor (el de NVIDIA empieza con "nvidia/"). Si la corrida se cortó
    # antes de la primera llamada, no hay modelo: queda el proveedor.
    title = (f"{meta['prompt_version']} · {meta['model'] or meta['provider']} · {_when(meta)}"
             f" · {meta['split']}, examen {meta['exam_sha256'][:6]} · {s['n']} casos")
    if not meta["complete"]:
        title += f" · INCOMPLETA: la cortó {meta['aborted_by']}"
    lines = [f"== {title} =="]
    if not s["n"]:
        return "\n".join(lines + ["Sin casos."])
    lines.append(f"Exactitud: {_share(s['hits'], s['n'])}")
    for category in CATEGORIES:
        if category in s["by_category"]:
            alert = "  <- bajo el umbral" if category in s["below_threshold"] else ""
            lines.append(f"  {category:<10} {_share(*s['by_category'][category])}{alert}")
    parts = []
    for difficulty in DIFFICULTIES:  # en orden: easy, ambiguous, hard
        if difficulty in s["by_difficulty"]:
            k, n = s["by_difficulty"][difficulty]
            parts.append(f"{difficulty} {k}/{n}")
    lines.append("Por dificultad: " + ", ".join(parts))
    errors = ", ".join(f"{error} {count}" for error, count in s["errors"].items())
    lines.append(f"JSON válido: {s['valid']}/{s['n']}" + (f" (sin respuesta válida: {errors})" if errors else "")
                 + f" · categoría incorrecta: {s['wrong_category']}")
    p50, p95 = s["latency"]
    lines.append(f"Latencia por caso: p50 {p50:.2f} s, p95 {p95:.2f} s")
    if not s["hits"]:
        per_hit = "sin aciertos"
    elif s["cost_unknown"] == s["n"]:
        per_hit = "costo por acierto desconocido"
    else:
        # Lo que no se sabe no está en el total: con casos sin costo conocido, el costo por acierto
        # es un piso, y dice "al menos". null no es 0, tampoco acá (fase 4).
        per_hit = ("al menos " if s["cost_unknown"] else "") + f"USD {s['cost'] / s['hits']:.6f} por acierto"
    unknown = f" + {s['cost_unknown']} caso(s) sin costo conocido" if s["cost_unknown"] else ""
    lines.append(f"Costo: USD {s['cost']:.6f}{unknown} ({per_hit}) · {s['calls_per_case']:.2f} llamadas por caso")
    lines.append(f"Bajo el umbral de {THRESHOLD:.2f}: {', '.join(s['below_threshold']) or 'ninguna'}")
    return "\n".join(lines)


def format_comparison(title: str, a: dict, b: dict) -> str:
    """El bloque de texto que compara dos corridas completas del mismo examen."""
    d = compare(a, b)
    p = mcnemar(len(d["fixed"]), len(d["broken"]))
    changed = ", ".join(f"{id_} ({old} -> {new})" for id_, old, new in d["changed"])
    return "\n".join([
        f"== {title} ==",
        f"Cambiaron de categoría: {len(d['changed'])} de {d['n']}" + (f": {changed}" if changed else ""),
        f"Arreglados: {len(d['fixed'])} ({', '.join(d['fixed']) or '-'}) · rotos: {len(d['broken'])} ({', '.join(d['broken']) or '-'})",
        f"McNemar exacto: p = {p:.3f} ({'difícil de explicar por azar' if p < 0.05 else 'la diferencia puede ser ruido'})",
    ])


def _when(meta: dict) -> str:
    """Una corrida en un título: su número no alcanza, porque cada vez que se lanza el runner vuelve
    a empezar en r1. La fecha y la hora la distinguen."""
    return f"r{meta['run']} ({meta['timestamp'][5:16].replace('T', ' ')} UTC)"


def _versions(prompt_a: tuple, prompt_b: tuple) -> tuple[str, str]:
    """Las dos versiones de una comparación de prompts. Si es la misma versión con otro hash (alguien
    editó el YAML en vez de crear otra versión), lo dice."""
    if prompt_a[0] != prompt_b[0]:
        return prompt_a[0], prompt_b[0]
    return f"{prompt_a[0]} ({prompt_a[1][:6]})", f"{prompt_b[0]} ({prompt_b[1][:6]})"


def print_report(runs: list[dict]) -> None:
    """Imprime cada corrida y después compara las completas, solo dentro del mismo examen."""
    for run in runs:
        print(format_run(run), end="\n\n")
    complete = [run for run in runs if run["run"]["complete"]]
    if len(complete) < len(runs):
        print("Las corridas incompletas no se comparan: les faltan casos.", end="\n\n")
    # Examen (su huella y el split) -> configuración (prompt con su hash, modelo con su proveedor) ->
    # sus corridas, en el orden en que llegaron. Dos corridas de exámenes distintos no se comparan: no
    # responden las mismas preguntas.
    exams = {}
    for run in complete:
        m = run["run"]
        config = ((m["prompt_version"], m["prompt_hash"]), (m["provider"], m["model"]))
        exams.setdefault((m["exam_sha256"], m["split"]), {}).setdefault(config, []).append(run)
    if len(exams) > 1:
        print(f"Hay corridas de {len(exams)} exámenes distintos (otros casos o split): solo se comparan dentro de cada uno."
              " El examen de cada corrida está en su título.", end="\n\n")
    for configs in exams.values():
        for ((version, _), (_, model)), group in configs.items():
            for other in group[1:]:  # el ruido: la misma configuración, la primera corrida contra cada una de las demás
                print(format_comparison(f"Ruido · {version} · {model}: {_when(group[0]['run'])} vs {_when(other['run'])}",
                                        group[0], other), end="\n\n")
        # Dos configuraciones se comparan solo si difieren en UNA cosa, el prompt o el modelo, con la
        # primera corrida de cada una. Con las dos distintas, no se sabría a cuál atribuir la
        # diferencia: es comparar ceteris paribus.
        skipped = 0
        for (prompt_a, model_a), (prompt_b, model_b) in itertools.combinations(configs, 2):
            a, b = configs[(prompt_a, model_a)][0], configs[(prompt_b, model_b)][0]
            if model_a == model_b and prompt_a != prompt_b:
                va, vb = _versions(prompt_a, prompt_b)
                title = f"Prompts · {model_a[1]}: {va} {_when(a['run'])} vs {vb} {_when(b['run'])}"
            elif prompt_a == prompt_b and model_a != model_b:
                title = f"Modelos · {prompt_a[0]}: {model_a[1]} {_when(a['run'])} vs {model_b[1]} {_when(b['run'])}"
            else:
                skipped += 1
                continue
            print(format_comparison(title, a, b), end="\n\n")
        if skipped:
            print(f"No se comparan {skipped} par(es) de configuraciones que difieren en el prompt Y en el modelo:"
                  " no se sabría a cuál atribuir la diferencia.", end="\n\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reporte de corridas de evals ya guardadas (no llama al modelo).")
    parser.add_argument("files", nargs="+", help='Archivos de evals/results/. Acepta patrones: "evals/results/*.json".')
    args = parser.parse_args(argv)
    # PowerShell no expande el * para un programa como python: el patrón llega tal cual, y lo
    # expandimos acá. Ordenados por nombre, que empieza con la fecha: de la más vieja a la más nueva.
    paths = [Path(p) for pattern in args.files for p in (sorted(glob.glob(pattern)) or [pattern])]
    try:
        # utf-8-sig: una corrida re-guardada desde PowerShell puede traer BOM. ValueError cubre un
        # JSON roto y un archivo que no es UTF-8 (UnicodeDecodeError es un ValueError).
        runs = [json.loads(path.read_text(encoding="utf-8-sig")) for path in paths]
    except (OSError, ValueError) as error:
        print(f"No se pudo leer una corrida: {error}", file=sys.stderr)
        return 2
    print_report(runs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
