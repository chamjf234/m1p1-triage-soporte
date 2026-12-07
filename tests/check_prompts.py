"""Spec de los prompts versionados (prompts/*.yaml): lo que cumple cada versión, sin llamar a una API.

Para cada versión:
- Carga como un dict con "system" y "user" de texto, y su campo version dice el nombre del archivo.
  Las métricas usan el nombre del archivo: un YAML copiado que nadie actualizó mentiría en silencio.
- La plantilla user lleva un solo {ticket}, entre <ticket> y </ticket> (M1L4), y se llena con un
  ticket que trae llaves sin romperse.
- El system nombra las 4 categorías de src/schemas.py (fila 9 del repaso) y los 4 campos del
  contrato: NVIDIA no ve el schema, así que el prompt es lo único que le dice qué va en cada uno
  (fila 10).
Entre versiones: no hay dos con el mismo texto, y ninguna versión ya medida cambió de texto (M1L2:
su hash tiene que ser el de sus corridas en evals/results/).
Y lo propio de cada versión de la fase 6:
- v0, la línea base: es v1 sin el contexto de negocio, y nada más (lo que va antes de la tarea solo se
  revisa para que no diga Nubbix ni copie una viñeta de v1).
- v2: sus ejemplos son tickets de dev, textuales y con su categoría del dataset (fila 7 del repaso);
  conserva las reglas de seguridad de v1; y describe los campos en prosa, sin la línea de sintaxis JSON
  ni llaves (fila 10).

No llama a ninguna API. Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_prompts
"""
import json
import re
import sys

from evals.dataset import load_dataset
from src.metrics import prompt_hash
from src.prompts import PROMPTS_DIR, available_versions, build_messages, load_prompt
from src.schemas import CATEGORIES, TriageResponse

resultados = []  # lista de (nombre_del_caso, paso_bien: bool)


def check(nombre, ok, detalle=""):
    # El detalle en una sola línea y corto: alcanza para saber qué mirar.
    texto = str(detalle).replace("\n", " | ")[:300]
    resultados.append((nombre if ok or not texto else f"{nombre}  -> {texto}", bool(ok)))


def normalizar(texto):
    """El texto con los espacios y los saltos de línea colapsados: el YAML corta las líneas largas."""
    return " ".join(texto.split())


def es_prompt(prompt):
    return isinstance(prompt, dict) and all(isinstance(prompt.get(k), str) for k in ("system", "user"))


versiones = available_versions()
check("existen v0, v1 y v2", {"v0", "v1", "v2"} <= set(versiones), versiones)

prompts = {}
for version in versiones:
    try:
        prompts[version] = load_prompt(version)
    except Exception as error:  # un YAML roto es un FALLA de su versión, no un traceback que corta la spec
        check(f"{version}: carga", False, f"{type(error).__name__}: {error}")

CAMPOS = tuple(TriageResponse.model_fields)  # answer, confidence, category, actions
TICKET = "Me cobraron {dos} veces"  # con llaves: el ticket entra como valor, no como plantilla

for version, prompt in prompts.items():
    check(f"{version}: trae system y user, de texto", es_prompt(prompt), type(prompt).__name__)
    if not es_prompt(prompt):
        continue
    check(f"{version}: su campo version dice {version}", prompt.get("version") == version, prompt.get("version"))
    user = prompt["user"]
    try:
        armado = build_messages(prompt, TICKET)[1]["content"]
    except Exception as error:
        armado = f"{type(error).__name__}: {error}"
    entre_etiquetas = user.count("{ticket}") == 1 and "<ticket>" in user and "</ticket>" in user and (
        user.index("<ticket>") < user.index("{ticket}") < user.index("</ticket>"))
    check(f"{version}: la plantilla user lleva un solo {{ticket}}, entre <ticket> y </ticket>",
          entre_etiquetas and armado.count(TICKET) == 1, armado)
    check(f"{version}: el system nombra las 4 categorías", all(c in prompt["system"] for c in CATEGORIES),
          [c for c in CATEGORIES if c not in prompt["system"]])
    check(f"{version}: el system nombra los 4 campos del contrato", all(c in prompt["system"] for c in CAMPOS),
          [c for c in CAMPOS if c not in prompt["system"]])

huellas = {}
for version, prompt in prompts.items():
    if es_prompt(prompt):
        huellas.setdefault(prompt_hash(prompt), []).append(version)
check("no hay dos versiones con el mismo texto", all(len(v) == 1 for v in huellas.values()),
      [v for v in huellas.values() if len(v) > 1])

# Una versión ya medida no se edita (M1L2): su texto tiene que ser el de sus corridas. La carpeta sale
# de PROMPTS_DIR y no de evals.runner, que importa src.main, y src.main carga el .env.
medidas, ilegibles = {}, []
for archivo in sorted((PROMPTS_DIR.parent / "evals" / "results").glob("*.json")):
    try:
        corrida = json.loads(archivo.read_text(encoding="utf-8-sig"))["run"]
        v, huella = corrida["prompt_version"], corrida["prompt_hash"]  # las dos antes de anotar
        medidas.setdefault(v, set()).add(huella)
    except Exception as error:  # una corrida ilegible es un FALLA, no un traceback que corta la spec
        ilegibles.append(f"{archivo.name}: {type(error).__name__}")
editadas = {v: {"corridas": sorted(h), "ahora": prompt_hash(prompts[v])}
            for v, h in medidas.items() if es_prompt(prompts.get(v)) and h != {prompt_hash(prompts[v])}}
check("ninguna versión ya medida cambió de texto (su hash es el de sus corridas)",
      not editadas and not ilegibles, editadas or ilegibles)

# ---------- v0: v1 sin el contexto de negocio, y nada más (decisión de la fase 6) ----------
v0, v1 = prompts.get("v0"), prompts.get("v1")
CONTEXTO = "v0 no trae el contexto de negocio: ni Nubbix, ni las definiciones ni las reglas de v1"
CONSERVA = "v0 conserva de v1 la tarea, la línea de formato JSON y la plantilla user, y no agrega nada más"
if es_prompt(v0) and es_prompt(v1):
    s0, s1 = normalizar(v0["system"]), normalizar(v1["system"])
    # Las definiciones de las categorías y las reglas de v1 son sus renglones que empiezan con "- ".
    vinetas_v1 = [linea.strip() for linea in v1["system"].splitlines() if linea.strip().startswith("- ")]
    check(CONTEXTO, "nubbix" not in s0.lower() and not any(v in v0["system"] for v in vinetas_v1),
          [v for v in vinetas_v1 if v in v0["system"]] or "nombra a Nubbix")
    try:
        tarea = s1[s1.index("Recibes un ticket"):s1.index("Categorías:")].strip()
        formato = s1[s1.index("Responde SOLO"):].strip()
    except ValueError:
        tarea = formato = ""
    if not tarea:  # sin las marcas de v1, en ese orden, no hay contra qué comparar
        check(CONSERVA, False, "v1 no tiene, en este orden, 'Recibes un ticket', 'Categorías:' y 'Responde SOLO'")
    else:
        # "y nada más": después del rol, v0 es la tarea de v1, la lista de nombres y el formato de v1.
        resto = f"{tarea} Categorías: {', '.join(CATEGORIES)}. {formato}"
        check(CONSERVA, s0.endswith(resto) and v0["user"] == v1["user"],
              {"tarea": tarea in s0, "formato": formato in s0, "nada más": s0.endswith(resto), "user": v0["user"] == v1["user"]})
else:
    check(CONTEXTO, False, "falta v0 o v1")
    check(CONSERVA, False, "falta v0 o v1")

# ---------- v2: la política, los ejemplos de dev y los campos en prosa (decisión de la fase 6) ----------
v2 = prompts.get("v2")
EJEMPLOS = "v2 trae ejemplos, y todos son tickets de dev, textuales y con su categoría del dataset (fila 7 del repaso)"
SEGURIDAD = "v2 conserva textuales las reglas de seguridad de v1"
PROSA = "v2 describe los campos en prosa, sin la línea de sintaxis JSON de v1 (fila 10 del repaso)"
if es_prompt(v2) and es_prompt(v1):
    s1, s2 = normalizar(v1["system"]), normalizar(v2["system"])
    try:
        dev = {normalizar(caso.ticket): caso.expected_category for caso in load_dataset() if caso.split == "dev"}
    except Exception as error:  # un dataset roto lo reporta check_dataset; acá, sin dev no hay contra qué comparar
        dev = {}
        check("el dataset carga, para leer los tickets de dev", False, f"{type(error).__name__}: {error}")
    # Cada ejemplo es 'Ticket: "..."', con el ticket textual entre comillas dobles, y después 'Categoría: <la del
    # dataset>.'. [^"] también toma un salto de línea: un ticket que el YAML cortó en dos renglones se revisa igual.
    ejemplos = [(normalizar(t), c) for t, c in re.findall(r'Ticket: "([^"]+)"\s+Categoría: (\w+)', v2["system"])]
    malos = [f"{t[:40]}...: {c}, y el dataset dice {dev.get(t, 'que no es de dev')}" for t, c in ejemplos if dev.get(t) != c]
    # Un ejemplo que el regex no vio (otro formato, o sin su Categoría:) pasaría sin revisar: los rótulos se cuentan.
    rotulos = {v2["system"].count('Ticket: "'), v2["system"].count("Categoría:")}
    check(EJEMPLOS, bool(ejemplos) and not malos and rotulos == {len(ejemplos)},
          malos or f"{len(ejemplos)} ejemplos con Ticket y Categoría, y rótulos {sorted(rotulos)}")
    try:
        reglas = s1[s1.index("Reglas:"):s1.index("Responde SOLO")].strip()
    except ValueError:  # v1 cambió: sin sus marcas no hay contra qué comparar
        reglas = "v1 no tiene 'Reglas:' o 'Responde SOLO'"
    check(SEGURIDAD, reglas in s2, reglas)
    # Sin llaves: una línea de sintaxis reescrita ("responde con un JSON así: {...}") también se nota.
    check(PROSA, "Responde SOLO" not in s2 and "{" not in s2)
else:
    for nombre in (EJEMPLOS, SEGURIDAD, PROSA):
        check(nombre, False, "falta v1 o v2")

# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
