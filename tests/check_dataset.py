"""Spec del dataset de evals: el formato de cada línea (evals/dataset.py) y el dataset de verdad.

Dos partes:
1. load_dataset() con datasets de prueba, escritos acá en archivos temporales. Prueban que un
   error de formato se nota, con su número de línea, sin depender del dataset real.
2. El evals/dataset.jsonl de verdad: que cargue y que cumpla lo que pide la fase 5 (D2 y M1L5).
   Mientras no esté escrito, esta parte falla: es la lista de lo que falta.

No llama a ninguna API. Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_dataset
"""
import atexit
import json
import shutil
import sys
import tempfile
from pathlib import Path

try:
    from evals.dataset import DATASET_PATH, load_dataset
except ImportError as error:
    sys.exit(f"Todavía no existe lo que esta spec importa de evals/dataset.py:\n  {error}")
from src.prompts import available_versions, load_prompt
from src.schemas import CATEGORIES

# Los datasets de prueba van a un directorio temporal, que atexit borra al salir, también si la
# spec se corta con una excepción.
TMP = Path(tempfile.mkdtemp(prefix="check_dataset_"))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)

resultados = []  # lista de (nombre_del_caso, paso_bien: bool)


def check(nombre, ok, detalle=""):
    # El detalle en una sola línea: un mensaje con varios problemas trae saltos de línea.
    texto = str(detalle).replace("\n", " | ")[:300]
    resultados.append((nombre if ok or not texto else f"{nombre}  -> {texto}", bool(ok)))


def caso(**cambios):
    """Una línea válida del dataset, con los cambios pedidos. Un cambio a None borra esa clave."""
    linea = {
        "id": "EV-001",
        "ticket": "Me cobraron dos veces la suscripción",
        "expected_category": "billing",
        "difficulty": "easy",
        "split": "holdout",
        "note": "Doble cobro: billing sin duda.",
    }
    linea.update(cambios)
    return json.dumps({clave: valor for clave, valor in linea.items() if valor is not None}, ensure_ascii=False)


def cargar(*lineas, encoding="utf-8"):
    """Escribe estas líneas en un archivo temporal nuevo y devuelve (casos, mensaje de error)."""
    path = TMP / f"{len(list(TMP.iterdir()))}.jsonl"
    path.write_text("\n".join(lineas) + "\n", encoding=encoding)
    try:
        return load_dataset(path), ""
    except ValueError as error:
        return None, str(error)
    except Exception as error:  # como en las otras specs: FALLA, sin cortar la spec
        # Sin el texto del error: si trajera "línea 2" y el campo, un raise Exception(...) en
        # vez de ValueError pasaría los casos de falla().
        return None, f"levantó {type(error).__name__}, no ValueError"


def falla(nombre, linea, *esperado):
    """La línea 2 tiene un error de formato: el mensaje tiene que nombrar la línea y lo esperado."""
    _, error = cargar(caso(id="EV-000", ticket="Ticket de relleno, válido"), linea)
    check(nombre, error and all(texto in error for texto in ("línea 2", *esperado)), error or "no falló")


# ---------- 1. El formato de cada línea (load_dataset, con datasets de prueba) ----------
casos, error = cargar(caso(), caso(id="EV-002", ticket="El dashboard tira error 500", expected_category="technical", split="dev"), "")
check("dos casos válidos y una línea vacía al final -> 2 casos", casos is not None and len(casos) == 2, error)
check("cada caso trae sus campos (el segundo: technical, dev)",
      bool(casos) and (casos[1].id, casos[1].expected_category, casos[1].split) == ("EV-002", "technical", "dev"))
casos, error = cargar(caso(), encoding="utf-8-sig")
check("un archivo guardado como UTF-8 con BOM (Out-File -Encoding utf8, el Bloc de notas) carga igual", casos is not None, error)
_, error = cargar(caso(), encoding="utf-16")
check("un archivo en UTF-16 (el > de PowerShell 5.1) -> error que dice que no está en UTF-8",
      "no está en UTF-8" in error, error or "no falló")

falla("categoría que no existe ('Billing') -> nombra la línea y el campo", caso(expected_category="Billing"), "expected_category")
falla("un campo de más ('categoria', mal escrito) -> error", caso(categoria="billing"), "categoria")
falla("sin note -> error", caso(note=None), "note")
falla("un ticket de solo espacios -> error", caso(ticket="   "), "ticket")
falla("un id de solo espacios -> error", caso(id="   "), "id:")
falla("una nota de solo espacios -> error", caso(note="   "), "note")
falla("una dificultad que no existe ('ambiguo') -> error", caso(difficulty="ambiguo"), "difficulty")
falla("una línea con dos errores -> nombra los dos campos", caso(expected_category="Billing", note=None),
      "expected_category", "note")
falla("un split que no existe ('test') -> error", caso(split="test"), "split")
falla("JSON roto -> error con su línea, sin traceback", '{"id": "EV-009", "ticket": ', "JSON")

_, error = cargar(caso(), caso(ticket="Otro ticket"))
check("id repetido -> dice en qué línea está el original",
      bool(error) and all(texto in error for texto in ("línea 2", "EV-001", "línea 1")), error or "no falló")
_, error = cargar(caso(), caso(id="EV-002", ticket="  me COBRARON dos veces   la suscripción "))
check("el mismo ticket con otras mayúsculas y espacios -> repetido",
      bool(error) and "línea 2" in error and "repite" in error, error or "no falló")
_, error = cargar(caso(expected_category="Billing"), caso(id="EV-002", ticket="Otro ticket válido"),
                  caso(id="EV-003", ticket="Un tercero", note=None))
check("varios errores -> los trae todos (líneas 1 y 3), no solo el primero",
      bool(error) and "2 problema(s)" in error and "línea 1" in error and "línea 3" in error, error or "no falló")
_, error = cargar(caso(), "   ", caso(id="EV-002", ticket="Otro ticket válido", split="test"))
check("una línea en blanco en el medio no cuenta como error ni corre la numeración -> línea 3",
      bool(error) and "1 problema(s)" in error and "línea 3:" in error, error or "no falló")


# ---------- 2. El dataset de verdad (evals/dataset.jsonl) ----------
casos, error = [], ""
if not DATASET_PATH.exists():
    error = "todavía no existe evals/dataset.jsonl: se escribe a mano, con la guía 5.1"
else:
    try:
        casos = load_dataset()
    except ValueError as problema:
        error = str(problema)
    except Exception as problema:  # FALLA con el motivo, sin cortar la spec
        error = f"levantó {type(problema).__name__}, no ValueError: {problema}"
holdout = [c for c in casos if c.split == "holdout"]
dev = [c for c in casos if c.split == "dev"]


def por_categoria(grupo):
    return {categoria: sum(c.expected_category == categoria for c in grupo) for categoria in CATEGORIES}


check("evals/dataset.jsonl existe y carga sin errores", not error, error)
check("al menos 30 casos (la consigna)", len(casos) >= 30, f"tiene {len(casos)}")
check("holdout: al menos 8 casos por categoría (D2)", min(por_categoria(holdout).values()) >= 8, por_categoria(holdout))
check("holdout: las 4 categorías con la misma cantidad (M1L5: parejas)", len(set(por_categoria(holdout).values())) == 1,
      por_categoria(holdout))
check("dev: al menos 3 casos por categoría (D2)", min(por_categoria(dev).values()) >= 3, por_categoria(dev))
# Lo que distingue versiones son los casos difíciles (M1L5, punto 1): cada categoría del holdout
# tiene que tener al menos uno ambiguo y uno difícil.
faltan = [f"{categoria} sin {dificultad}" for categoria in CATEGORIES for dificultad in ("ambiguous", "hard")
          if not any(c.expected_category == categoria and c.difficulty == dificultad for c in holdout)]
check("holdout: cada categoría tiene al menos un caso ambiguous y uno hard (M1L5)", not faltan, faltan)
# Un ticket del holdout copiado en un prompt (por ejemplo, como ejemplo few-shot en la fase 6)
# sería darle al modelo una respuesta del examen (fila 19d). Lo de dev sí puede ir en un prompt.
prompts = " ".join(" ".join((load_prompt(v)["system"] + " " + load_prompt(v)["user"]).lower().split()) for v in available_versions())
# Un ticket de 1 o 2 palabras ("acceso") aparece en cualquier prompt como palabra suelta: no cuenta.
copiados = [c.id for c in holdout if len(c.ticket.split()) >= 3 and " ".join(c.ticket.lower().split()) in prompts]
check("ningún ticket del holdout aparece en un prompt (fila 19d)", not copiados, copiados)


# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

print(f"\nDataset: {len(casos)} casos ({len(holdout)} holdout, {len(dev)} dev)")
print(f"  holdout por categoría: {por_categoria(holdout)}")
print(f"  dev por categoría:     {por_categoria(dev)}")
if error and DATASET_PATH.exists():
    # Entero y una línea por problema: el detalle de check() se corta en 300 caracteres, y
    # la gracia de juntar todos los problemas es corregirlos en una sola pasada.
    print(f"\n{error}")

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
