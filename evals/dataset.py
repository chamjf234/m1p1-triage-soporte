"""El dataset de evaluación: los casos de evals/dataset.jsonl (M1L5 → Datasets de evaluación).

Un caso es un ticket con su REFERENCIA: la categoría correcta, decidida por un humano ANTES de
correr el modelo, y una nota con el porqué. Sin referencia no hay nada que evaluar, solo
respuestas. Cada línea del archivo es un caso:

    {"id": "EV-001", "ticket": "...", "expected_category": "billing", "difficulty": "easy",
     "split": "holdout", "note": "por qué está este caso y por qué esa etiqueta"}

- difficulty: easy, ambiguous o hard. Lo que distingue a dos versiones de un prompt son los
  casos difíciles: los fáciles los aciertan todas (M1L5, punto 1).
- split: dev u holdout (D2 de la fase 5). Los ejemplos few-shot de la fase 6 se eligen mirando
  dev, y el score que se reporta sale de holdout. Si se eligieran mirando holdout, el número
  mediría qué tan bien nos copiamos el examen (fila 7 del repaso).
"""
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError

from src.schemas import Category

# Calculada desde este archivo, como PROMPTS_DIR en prompts.py: funciona desde cualquier carpeta.
DATASET_PATH = Path(__file__).resolve().parent / "dataset.jsonl"

# Una tupla y un Literal derivado de ella, como CATEGORIES y Category en schemas.py: los tres
# valores se escriben una sola vez, y el reporte (tarea 2) los usa para ordenar.
DIFFICULTIES = ("easy", "ambiguous", "hard")

# Un texto sin espacios a los costados y con al menos un carácter: "   " no es un ticket ni una
# nota. strip_whitespace guarda el texto ya recortado.
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Case(BaseModel):
    """Un caso del dataset. Si una línea no cumple, el error dice qué campo y por qué."""

    # extra="forbid": un campo mal escrito ("categoria" en vez de "expected_category") es un
    # error. Sin esto, Pydantic lo ignoraría y faltaría expected_category, o, si las dos claves
    # estuvieran, el caso se quedaría con una etiqueta que nadie revisó.
    # No hace falta strict=True, como en TriageResponse: leyendo JSON, Pydantic ya rechaza un
    # número o un booleano donde va texto (medido). Lo que strict evita allá, "0.9" como 0.9 o
    # true como 1.0, no aplica a estos campos.
    model_config = ConfigDict(extra="forbid")

    id: Text
    ticket: Text
    # El mismo Literal del contrato: las 4 categorías se escriben en un solo lugar (schemas.py).
    expected_category: Category
    difficulty: Literal[DIFFICULTIES]
    split: Literal["dev", "holdout"]
    note: Text


def load_dataset(path: Path = DATASET_PATH) -> list[Case]:
    """Lee el dataset y valida cada línea.

    Si algo está mal levanta ValueError con TODOS los problemas, cada uno con su número de
    línea: con 44 casos escritos a mano, corregirlos de a uno por corrida sería lento.
    """
    cases, problems = [], []
    lines_by_id, lines_by_ticket = {}, {}  # para decir en qué línea está el original
    # utf-8-sig y no utf-8: si el archivo se guardó "con BOM" (Out-File -Encoding utf8 de
    # PowerShell 5.1, "UTF-8 con BOM" del Bloc de notas), la primera línea empezaría con un
    # carácter invisible y no sería JSON.
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        # PowerShell 5.1 guarda en UTF-16 con ">" y con Out-File (sin -Encoding utf8), y en ANSI con
        # Set-Content: ya pasó en M1 (guía 0.1). El error de Python ("can't decode byte 0xff") no
        # dice qué hacer, este sí.
        raise ValueError(f"{path} no está en UTF-8: guárdalo como UTF-8 (en VS Code, abajo a la derecha)") from None
    # split("\n") y no splitlines(): splitlines() también corta en U+2028, U+0085 y otros
    # separadores que JSON permite dentro de un texto, y partiría un caso en dos. read_text ya
    # convierte "\r\n" en "\n".
    for number, line in enumerate(text.split("\n"), start=1):
        if not line.strip():
            continue  # una línea vacía (por ejemplo, al final del archivo) no es un caso
        try:
            # ponytail: una clave repetida en la misma línea ({"note": "a", "note": "b"}) se queda
            # con la última, sin aviso, como en json.loads. Detectarla pide object_pairs_hook; con
            # 44 líneas escritas a mano alcanza con revisarlas.
            case = Case.model_validate_json(line)
        except ValidationError as error:
            # El formato compacto de triage.py: "campo: mensaje", sin el input_value. Un JSON
            # roto no tiene campo (loc vacío), así que queda solo el mensaje.
            detail = "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" if e["loc"] else e["msg"] for e in error.errors()
            )
            problems.append(f"línea {number}: {detail}")
            continue
        # El ticket se compara normalizado (minúsculas y espacios simples): el mismo texto con
        # otra mayúscula sería un caso repetido que cuenta dos veces en el score.
        key = " ".join(case.ticket.lower().split())
        if case.id in lines_by_id:
            problems.append(f"línea {number}: el id {case.id} ya está en la línea {lines_by_id[case.id]}")
        elif key in lines_by_ticket:
            problems.append(f"línea {number}: el ticket de {case.id} repite el de la línea {lines_by_ticket[key]}")
        else:
            lines_by_id[case.id] = lines_by_ticket[key] = number
            cases.append(case)
    if problems:
        raise ValueError(f"{path} tiene {len(problems)} problema(s):\n" + "\n".join(problems))
    return cases
