"""Spec del reporte de evals (evals/report.py): las cuentas, con números conocidos.

No llama a ninguna API: las corridas son diccionarios escritos acá, con el formato que escribe el
runner. Los valores esperados se calcularon a mano (y con la fórmula de cada estadístico), sin
leer report.py.

Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_report
"""
import atexit
import contextlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

try:
    from evals.report import THRESHOLD, compare, format_run, main, mcnemar, p50_p95, print_report, summarize, wilson
except ImportError as error:
    sys.exit(f"Todavía no existe lo que esta spec importa de evals/report.py:\n  {error}")

TMP = Path(tempfile.mkdtemp(prefix="check_report_"))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)

resultados = []  # lista de (nombre_del_caso, paso_bien: bool)


def check(nombre, ok, detalle=""):
    texto = str(detalle).replace("\n", " | ")[:300]
    resultados.append((nombre if ok or not texto else f"{nombre}  -> {texto}", bool(ok)))


def caso(id_, expected, got, difficulty="easy", error=None, latency=1.0, cost=0.0003, calls=1):
    """El resultado de un caso, como lo escribe el runner. latency y cost se reparten entre las llamadas."""
    return {
        "id": id_, "split": "holdout", "difficulty": difficulty, "ticket": f"ticket {id_}",
        "expected": expected, "got": got, "error": error, "response": None,
        "calls": [{"provider": "anthropic", "model": "claude-haiku-5-5", "attempt": i + 1,
                   "latency_s": latency / calls, "cost_usd": None if cost is None else cost / calls}
                  for i in range(calls)],
    }


NVIDIA = "nvidia/nemotron-3.5-super-vl-120b-a12b"


def corrida(casos, version="v1", provider="anthropic", numero=1, complete=True, aborted_by=None, sha="a1b2c3d4e5f6",
            model="claude-haiku-5-5", hora="11:00"):
    """hora fija el timestamp de la corrida, para que los títulos del reporte (que la traen) sean fijos."""
    return {"run": {"run_id": f"x_{version}_{provider}_r{numero}", "prompt_version": version, "prompt_hash": "0" * 12,
                    "provider": provider, "model": model, "split": "holdout", "run": numero,
                    "timestamp": f"2026-12-07T{hora}:00+00:00",
                    "exam_sha256": sha, "complete": complete, "aborted_by": aborted_by},
            "cases": casos}


def impreso(funcion, *args):
    """Lo que la función imprime en stdout, como texto."""
    salida = io.StringIO()
    with contextlib.redirect_stdout(salida):
        devuelto = funcion(*args)
    return salida.getvalue(), devuelto


# ---------- Los estadísticos, contra cuentas hechas a mano ----------
redondo = lambda par: tuple(round(x, 3) for x in par)
check("wilson(6, 8) -> (0.409, 0.929)", redondo(wilson(6, 8)) == (0.409, 0.929), wilson(6, 8))
# El intervalo "de libro" daría [1, 1] con 8/8: Wilson deja el borde inferior en 0,676.
check("wilson(8, 8) -> (0.676, 1.0): 8 aciertos no prueban un 100%", redondo(wilson(8, 8)) == (0.676, 1.0), wilson(8, 8))
check("wilson(0, 8) -> (0.0, 0.324)", redondo(wilson(0, 8)) == (0.0, 0.324), wilson(0, 8))
check("mcnemar(6, 0) -> 0.03125 (2 × 0,5^6)", mcnemar(6, 0) == 0.03125, mcnemar(6, 0))
check("mcnemar(3, 1) -> 0.625 (2 × 5/16)", mcnemar(3, 1) == 0.625, mcnemar(3, 1))
check("mcnemar(0, 0) -> 1.0 (nada cambió)", mcnemar(0, 0) == 1.0)
check("mcnemar(2, 2) -> 1.0 (las dos colas pasan de 1 y se recortan)", mcnemar(2, 2) == 1.0, mcnemar(2, 2))
check("p50_p95 de 1 a 20 -> (10.5, 19.05), como np.percentile", p50_p95(list(range(1, 21))) == (10.5, 19.05), p50_p95(list(range(1, 21))))
check("p50_p95 de un solo valor -> ese valor dos veces", p50_p95([2.5]) == (2.5, 2.5))
# Con 8/8 la cuenta ya da 1.0 justo: el ruido de float aparece con n = 5 (y 19, 23...).
check("wilson no se sale de [0, 1]: sin recortar, 0/5 da -2,8e-17 y 5/5 da 1.0000000000000002",
      wilson(0, 5)[0] >= 0.0 and wilson(5, 5)[1] <= 1.0, (wilson(0, 5), wilson(5, 5)))

# ---------- Una corrida de 32 casos, 8 por categoría, con los números calculados a mano ----------
# Por categoría: 3 easy, 3 ambiguous y 2 hard. Los fallos:
# - billing 7/8: un ambiguous respondido como account.
# - technical 8/8.
# - account 5/8: dos ambiguous con otra categoría (billing y other) y un hard sin respuesta válida
#   (ContractError, tras 3 llamadas).
# - other 6/8: un ambiguous respondido como billing y un hard que el modelo se negó a responder
#   (ModelRefusal), con costo desconocido.
FALLOS = {
    ("billing", "ambiguous", 0): ("account", None, 1),
    ("account", "ambiguous", 0): ("billing", None, 1),
    ("account", "ambiguous", 1): ("other", None, 1),
    ("account", "hard", 0): (None, "ContractError", 3),
    ("other", "ambiguous", 0): ("billing", None, 1),
    ("other", "hard", 0): (None, "ModelRefusal", 1),
}
casos, numero = [], 0
for categoria in ("billing", "technical", "account", "other"):
    for dificultad, cuantos in (("easy", 3), ("ambiguous", 3), ("hard", 2)):
        for i in range(cuantos):
            numero += 1
            got, error, llamadas = FALLOS.get((categoria, dificultad, i), (categoria, None, 1))
            casos.append(caso(f"EV-{numero:02d}", categoria, got, dificultad, error, latency=numero / 10,
                              cost=None if error == "ModelRefusal" else 0.0003, calls=llamadas))
A = corrida(casos)
s = summarize(A)
check("aciertos: 26 de 32", (s["hits"], s["n"]) == (26, 32), (s["hits"], s["n"]))
check("por categoría: billing 7/8, technical 8/8, account 5/8, other 6/8",
      s["by_category"] == {"billing": (7, 8), "technical": (8, 8), "account": (5, 8), "other": (6, 8)}, s["by_category"])
check("por dificultad: easy 12/12, ambiguous 8/12, hard 6/8",
      s["by_difficulty"] == {"easy": (12, 12), "ambiguous": (8, 12), "hard": (6, 8)}, s["by_difficulty"])
check("bajo el umbral de 0,70: solo account (5/8 = 0,625; other 6/8 = 0,75 pasa)", s["below_threshold"] == ["account"], s["below_threshold"])
# 7/10 es justo 0,70: está EN el umbral, no debajo.
justo = summarize(corrida([caso(f"J-{i}", "billing", "billing" if i < 7 else "other") for i in range(10)]))
check("7/10 = 0,70 justo -> no queda bajo el umbral", THRESHOLD == 0.70 and justo["below_threshold"] == [], justo["below_threshold"])
check("JSON válido 30/32; categoría incorrecta 4, aparte de ContractError 1 y ModelRefusal 1 (fila 18e)",
      (s["valid"], s["wrong_category"], s["errors"]) == (30, 4, {"ContractError": 1, "ModelRefusal": 1}),
      (s["valid"], s["wrong_category"], s["errors"]))
check("latencia por caso (de 0,1 a 3,2 s): p50 1,65 s y p95 3,045 s",
      tuple(round(x, 3) for x in s["latency"]) == (1.65, 3.045), s["latency"])
check("costo: USD 0,0093 de 31 casos y 1 caso sin costo conocido (null no se suma como 0)",
      abs(s["cost"] - 0.0093) < 1e-12 and s["cost_unknown"] == 1, (s["cost"], s["cost_unknown"]))
check("llamadas por caso: 34/32 = 1,0625 (el ContractError hizo 3)", s["calls_per_case"] == 1.0625, s["calls_per_case"])
# Una llamada con costo null deja al caso entero sin costo conocido, y se cuentan casos, no llamadas.
medio = caso("M-1", "billing", "billing", calls=2)
medio["calls"][1]["cost_usd"] = None
sin_costo = summarize(corrida([medio, caso("M-2", "billing", "billing", cost=None, calls=2)]))
check("una llamada sin costo deja al caso entero sin costo conocido; se cuentan casos (2), no llamadas (3)",
      (sin_costo["cost"], sin_costo["cost_unknown"]) == (0, 2), (sin_costo["cost"], sin_costo["cost_unknown"]))

texto = format_run(A)
check("el título de la corrida trae el modelo, la hora (UTC) y el examen (los 6 primeros caracteres de su huella)",
      texto.startswith("== v1 · claude-haiku-5-5 · r1 (12-07 11:00 UTC) · holdout, examen a1b2c3 · 32 casos =="), texto.splitlines()[0])
sin_modelo = format_run(corrida([], model=None, complete=False, aborted_by="ConfigError"))
check("una corrida cortada antes de la primera llamada (model null) muestra el proveedor en el título",
      "== v1 · anthropic · r1 (12-07 11:00 UTC)" in sin_modelo and "INCOMPLETA: la cortó ConfigError" in sin_modelo, sin_modelo)
check("el texto trae la exactitud con su intervalo", "26/32" in texto and "IC 95%" in texto, texto)
check("el texto marca account bajo el umbral, y solo esa línea",
      texto.count("<- bajo el umbral") == 1 and "account" in [l.split()[0] for l in texto.splitlines() if "<- bajo el umbral" in l], texto)
check("el texto trae JSON válido, p95, el costo por acierto y el caso sin costo conocido",
      all(t in texto for t in ("JSON válido: 30/32", "p95", "por acierto", "1 caso(s) sin costo conocido")), texto)
# Las cuentas que el texto muestra, no solo que aparezcan las palabras.
check("el costo por acierto divide por los aciertos y, con un caso sin costo, es un piso: al menos USD 0,0093 / 26 = 0,000358",
      "al menos USD 0.000358 por acierto" in texto, texto)
check("el p50 va donde dice p50 (1,65 s), no el p95", "p50 1.65 s" in texto, texto)
check("cada categoría trae su intervalo: account 5/8 = 62.5% (IC 95%: 30.6% a 86.3%)",
      "5/8 = 62.5% (IC 95%: 30.6% a 86.3%)" in texto, texto)
sin_precio = format_run(corrida([caso(f"N-{i}", "billing", "billing", cost=None) for i in range(4)]))
check("sin ningún costo conocido: costo por acierto desconocido, no USD 0",
      "costo por acierto desconocido" in sin_precio and "USD 0.000000 por acierto" not in sin_precio, sin_precio)

# ---------- Comparar dos corridas ----------
# B arregla 3 casos (el ambiguous de billing, el ContractError de account y el refusal de other) y
# rompe 1 de technical. Va en orden invertido: los casos se emparejan por id, no por posición.
B_casos = json.loads(json.dumps(casos))
for c in B_casos:
    if c["id"] in ("EV-04", "EV-23", "EV-31"):
        c["got"], c["error"] = c["expected"], None
    if c["id"] == "EV-09":
        c["got"] = "account"
B = corrida(list(reversed(B_casos)), version="v2", hora="11:10")
d = compare(A, B)
check("arreglados EV-04, EV-23 y EV-31; roto EV-09, emparejando por id",
      (sorted(d["fixed"]), d["broken"], d["n"]) == (["EV-04", "EV-23", "EV-31"], ["EV-09"], 32), d)
check("cambiaron de categoría 4, también los que pasaron de null a una categoría",
      sorted(d["changed"]) == [("EV-04", "account", "billing"), ("EV-09", "technical", "account"),
                               ("EV-23", None, "account"), ("EV-31", None, "other")], d["changed"])
check("compare ordena por id aunque B venga invertida",
      d["fixed"] == ["EV-04", "EV-23", "EV-31"] and [id_ for id_, _, _ in d["changed"]] == ["EV-04", "EV-09", "EV-23", "EV-31"], d)
mal_a_mal = json.loads(json.dumps(casos))
for c in mal_a_mal:
    if c["id"] == "EV-20":
        c["got"] = "other"  # era billing (mal) y sigue mal, con otra categoría
d2 = compare(A, corrida(mal_a_mal, numero=2))
check("de una categoría mala a otra mala: cambió de categoría, sin arreglarse ni romperse",
      (d2["changed"], d2["fixed"], d2["broken"]) == ([("EV-20", "billing", "other")], [], []), d2)

salida, _ = impreso(print_report, [A, B])
check("v1 contra v2: arreglados 3, rotos 1 y McNemar p = 0.625",
      all(t in salida for t in ("Prompts · claude-haiku-5-5: v1 r1 (12-07 11:00 UTC) vs v2 r1 (12-07 11:10 UTC)", "Arreglados: 3", "rotos: 1", "p = 0.625")), salida)
A2 = json.loads(json.dumps(A))
A2["run"]["run"] = 2
A2["run"]["timestamp"] = "2026-12-07T11:03:00+00:00"
salida, _ = impreso(print_report, [A, A2])
check("dos corridas de la misma configuración -> el ruido, aunque no haya cambios",
      "Ruido · v1 · claude-haiku-5-5: r1 (12-07 11:00 UTC) vs r2 (12-07 11:03 UTC)" in salida and "Cambiaron de categoría: 0 de 32" in salida, salida)
incompleta = corrida(casos[:5], numero=2, complete=False, aborted_by="ProviderUnavailable")
salida, _ = impreso(print_report, [A, incompleta])
check("una corrida incompleta se muestra como INCOMPLETA y no se compara",
      "INCOMPLETA: la cortó ProviderUnavailable" in salida and "Ruido" not in salida, salida)
otro_dataset = corrida(casos, numero=2, sha="ffffffffffff")
salida, _ = impreso(print_report, [A, otro_dataset])
check("dos corridas con otros casos (otro examen) no se comparan", "Hay corridas de 2 exámenes distintos" in salida and "McNemar" not in salida, salida)
check("una corrida cortada antes del primer caso no rompe el reporte",
      "Sin casos." in format_run(corrida([], complete=False, aborted_by="ConfigError")))

# ---------- Qué se compara con qué ----------
# Dos configuraciones se comparan solo si difieren en UNA cosa, el prompt o el modelo (ceteris paribus).
otro_modelo = corrida(casos, provider="nvidia", model=NVIDIA)
salida, _ = impreso(print_report, [A, otro_modelo])
check("el mismo prompt con otro modelo (NVIDIA) es una comparación de Modelos, no Ruido",
      "Modelos · v1: claude-haiku-5-5 r1 (12-07 11:00 UTC) vs " + NVIDIA + " r1 (12-07 11:00 UTC)" in salida and "Ruido" not in salida, salida)
sonnet = json.loads(json.dumps(A2))
sonnet["run"]["model"] = "claude-sonnet-5-5"
salida, _ = impreso(print_report, [A, sonnet])
check("el mismo proveedor con otro modelo (Haiku vs Sonnet) es Modelos, no Ruido",
      "Modelos · v1: claude-haiku-5-5 r1 (" in salida and " vs claude-sonnet-5-5 r2 (" in salida and "Ruido" not in salida, salida)
editado = json.loads(json.dumps(A2))
editado["run"]["prompt_hash"] = "1" * 12
salida, _ = impreso(print_report, [A, editado])
check("v1 con el YAML editado (el mismo prompt_version, otro prompt_hash) es Prompts, con los hashes, no Ruido",
      "Prompts · claude-haiku-5-5: v1 (000000) r1 (" in salida and " vs v1 (111111) r2 (" in salida and "Ruido" not in salida, salida)
salida, _ = impreso(print_report, [A, corrida(casos, version="v2", provider="nvidia", model=NVIDIA)])
check("v1 con Haiku contra v2 con Nemotron: difieren el prompt Y el modelo, no se comparan",
      "McNemar" not in salida and "== Prompts" not in salida and "== Modelos" not in salida and "== Ruido" not in salida, salida)
check("y lo dice: 'No se comparan 1 par(es) de configuraciones que difieren en el prompt Y en el modelo'",
      "No se comparan 1 par(es) de configuraciones que difieren en el prompt Y en el modelo" in salida, salida)
salida, _ = impreso(print_report, [A, corrida(casos, provider="nvidia", model=NVIDIA), corrida(casos, version="v2", provider="nvidia", model=NVIDIA)])
titulos = [l for l in salida.splitlines() if l.startswith(("== Ruido", "== Prompts", "== Modelos"))]
check("tres configuraciones (v1 Haiku, v1 Nemotron, v2 Nemotron): 2 comparaciones, Modelos en v1 y Prompts en Nemotron; nunca v1 Haiku contra v2 Nemotron",
      len(titulos) == 2 and titulos[0].startswith("== Modelos · v1: claude-haiku-5-5 r1") and titulos[1].startswith("== Prompts · " + NVIDIA + ": v1 r1"), titulos)
check("y salta 1 par (v1 Haiku contra v2 Nemotron), con su nota", "No se comparan 1 par(es)" in salida, salida)
otro_split = json.loads(json.dumps(A2))
otro_split["run"]["split"] = "dev"
salida, _ = impreso(print_report, [A, otro_split])
check("dos corridas de splits distintos no se comparan: son otro examen",
      "Hay corridas de 2 exámenes distintos" in salida and "McNemar" not in salida, salida)
todo_bien = json.loads(json.dumps(casos))
for c in todo_bien:
    c["got"], c["error"] = c["expected"], None
salida, _ = impreso(print_report, [A, B, corrida(todo_bien, version="v3", hora="11:20")])
check("con tres versiones del prompt hay 3 comparaciones de Prompts (v1-v2, v1-v3, v2-v3)",
      salida.count("== Prompts ·") == 3, salida)
check("la lectura del p: 3 arreglos y 1 rotura (0,625) puede ser ruido; 6 y 0 (0,031) no",
      "p = 0.625 (la diferencia puede ser ruido)" in salida and "p = 0.031 (difícil de explicar por azar)" in salida, salida)

# Dos factores aunque las versiones se llamen igual: el YAML editado (otro hash) Y otro modelo.
v1_editado_nvidia = corrida(casos, numero=2, provider="nvidia", model=NVIDIA, hora="11:05")
v1_editado_nvidia["run"]["prompt_hash"] = "1" * 12
salida, _ = impreso(print_report, [A, v1_editado_nvidia])
check("v1 con Haiku contra v1 editado (otro hash) con Nemotron: difieren el prompt Y el modelo, no se comparan",
      "McNemar" not in salida, salida)
# Exámenes distintos con configuraciones distintas: tampoco, aunque difieran en una sola cosa.
v2_otro_dataset = corrida(B["cases"], version="v2", sha="ffffffffffff", hora="11:10")
salida, _ = impreso(print_report, [A, v2_otro_dataset])
check("v1 y v2 sobre datasets distintos: no se comparan, aunque difieran solo en el prompt",
      "Hay corridas de 2 exámenes distintos" in salida and "McNemar" not in salida, salida)
salida, _ = impreso(print_report, [A, B])
check("con un solo examen no aparece el aviso de exámenes distintos", "exámenes distintos" not in salida, salida)
# Un costo conocido de 0 (el tier gratuito de NVIDIA) no es "desconocido" ni un piso.
gratis = format_run(corrida([caso(f"G-{i}", "billing", "billing", cost=0.0) for i in range(4)], provider="nvidia", model=NVIDIA))
check("costo conocido de 0 (NVIDIA, tier gratuito): USD 0.000000 por acierto, sin 'al menos' ni 'desconocido'",
      "(USD 0.000000 por acierto)" in gratis, gratis)
# El ruido con tres corridas de la misma configuración: la primera contra cada una de las otras dos.
A3 = json.loads(json.dumps(A2))
A3["run"]["run"], A3["run"]["timestamp"] = 3, "2026-12-07T11:06:00+00:00"
salida, _ = impreso(print_report, [A, A2, A3])
check("tres corridas de la misma configuración: 2 de ruido, la primera contra cada una",
      salida.count("== Ruido ·") == 2 and "r1 (12-07 11:00 UTC) vs r3 (12-07 11:06 UTC)" in salida, salida)
check('con solo pares de una sola diferencia no sale la nota de pares salteados',
      'No se comparan' not in impreso(print_report, [A, B])[0], 'A y B difieren solo en el prompt')

# ---------- python -m evals.report, con archivos ----------
for run in (A, B):
    (TMP / f"{run['run']['run_id']}.json").write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")
salida, codigo = impreso(main, [str(TMP / "x_v1_anthropic_r1.json"), str(TMP / "x_v2_anthropic_r1.json")])
check("main con dos archivos -> exit 0 y la comparación", codigo == 0 and "p = 0.625" in salida, (codigo, salida[-200:]))
salida, codigo = impreso(main, [str(TMP / "*.json")])
check('main con un patrón ("*.json", que PowerShell no expande) -> lee los dos', codigo == 0 and "p = 0.625" in salida, (codigo, salida[-200:]))
with contextlib.redirect_stderr(io.StringIO()) as errores:
    salida, codigo = impreso(main, [str(TMP / "no-existe.json")])
check("main con un archivo que no existe -> exit 2 y un mensaje, sin traceback",
      codigo == 2 and "No se pudo leer" in errores.getvalue(), (codigo, errores.getvalue()))

# Un JSON cortado a la mitad, una corrida en UTF-16 y un ticket con tildes. Carpeta aparte: el patrón de arriba lee TMP/*.json.
(TMP / "otros").mkdir()
(TMP / "otros" / "cortado.json").write_text('{"run": {', encoding="utf-8")
(TMP / "otros" / "utf16.json").write_text(json.dumps(A), encoding="utf-16")
for nombre, archivo in (("un JSON cortado a la mitad", "cortado.json"), ("una corrida re-guardada en UTF-16", "utf16.json")):
    with contextlib.redirect_stderr(io.StringIO()) as errores:
        try:
            salida, codigo = impreso(main, [str(TMP / "otros" / archivo)])
        except Exception as error:  # como en las otras specs: FALLA, sin cortar la spec
            salida, codigo = "", f"levantó {type(error).__name__}"
    check(f"main con {nombre} -> exit 2 y un mensaje, sin traceback",
          codigo == 2 and "No se pudo leer" in errores.getvalue(), (codigo, errores.getvalue()))
con_tildes = json.loads(json.dumps(A))
con_tildes["cases"][0]["ticket"] = "ÍNDICE: ¿por qué me cobraron dos veces?"  # Í en UTF-8 es C3 8D: 0x8D no existe en cp1252
(TMP / "otros" / "tildes.json").write_text(json.dumps(con_tildes, ensure_ascii=False), encoding="utf-8")
try:
    salida, codigo = impreso(main, [str(TMP / "otros" / "tildes.json")])
except Exception as error:  # como en las otras specs: FALLA, sin cortar la spec
    salida, codigo = f"levantó {type(error).__name__}: {error}", None
check("main lee las corridas en UTF-8: un ticket con Í no la rompe en Windows",
      codigo == 0 and "26/32" in salida, (codigo, salida[-200:]))


# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
