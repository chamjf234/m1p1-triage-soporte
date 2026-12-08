"""Spec de src/cache.py y de cómo la usa la CLI (fase 8, el extra credit: caché con hash MD5).

No llama a ninguna API: la CLI corre en este mismo proceso con un proveedor falso que cuenta
sus llamadas. Todo se escribe en una carpeta temporal (CACHE_PATH y METRICS_PATH).

Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_cache
"""
import atexit
import contextlib
import io
import json
import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

TMP = Path(tempfile.mkdtemp(prefix="check_cache_"))
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
# Antes de importar src: así ni la CLI ni la caché pueden tocar los archivos reales.
os.environ["CACHE_PATH"] = str(TMP / "cache.json")
os.environ["METRICS_PATH"] = str(TMP / "metrics.jsonl")

try:
    import src.cache
    from src.cache import DEFAULT_PATH, Cache, key
except ImportError as error:
    sys.exit(f"Todavía no existe lo que esta spec importa de src/cache.py:\n  {error}")
from src.providers import LLMResult
from src.schemas import TriageResponse

logging.disable(logging.CRITICAL)  # los avisos esperables (caché ilegible) ensuciarían el reporte

resultados = []  # lista de (nombre_del_caso, paso_bien: bool)


def check(nombre, ok, detalle=""):
    texto = str(detalle).replace("\n", " | ")[:300]
    resultados.append((nombre if ok or not texto else f"{nombre}  -> {texto}", bool(ok)))


PROMPT = {"system": "Clasifica el ticket.", "user": "<ticket>\n{ticket}\n</ticket>"}
OTRO_PROMPT = {"system": "Clasifica el ticket, versión 2.", "user": "<ticket>\n{ticket}\n</ticket>"}
RESPUESTA = TriageResponse(answer="Revisamos el doble cobro.", confidence=0.9, category="billing", actions=["Verificar cargos"])


# ---------- 1. La clave ----------
base = key("me cobraron dos veces", PROMPT, "claude-haiku-5-5")
check("la clave es un MD5: 32 caracteres hexadecimales", len(base) == 32 and all(c in "0123456789abcdef" for c in base), base)
check("mismo ticket, prompt y modelo -> misma clave", base == key("me cobraron dos veces", PROMPT, "claude-haiku-5-5"))
check("los espacios de los bordes no cambian la clave", base == key("  me cobraron dos veces \n", PROMPT, "claude-haiku-5-5"))
check("otro texto -> otra clave (no se pasa a minúsculas)", base != key("Me cobraron dos veces", PROMPT, "claude-haiku-5-5"))
check("otro prompt -> otra clave", base != key("me cobraron dos veces", OTRO_PROMPT, "claude-haiku-5-5"))
check("otra plantilla user -> otra clave", base != key("me cobraron dos veces", {**PROMPT, "user": "Ticket: {ticket}"}, "claude-haiku-5-5"))
check("otro modelo -> otra clave", base != key("me cobraron dos veces", PROMPT, "otro-modelo"))


# ---------- 2. Guardar y leer ----------
check("el archivo por defecto es data/cache.json", DEFAULT_PATH.parts[-2:] == ("data", "cache.json"), DEFAULT_PATH)
check("CACHE_PATH cambia el archivo", Cache().path == TMP / "cache.json", Cache().path)
cache = Cache(TMP / "sub" / "cache.json")
check("sin archivo -> None, sin error", cache.get(base) is None)
cache.put(base, RESPUESTA)
check("put crea la carpeta y get devuelve la misma respuesta", cache.get(base) == RESPUESTA)
check("get de otra clave -> None", cache.get(key("otro", PROMPT, "m")) is None)
otra = TriageResponse(answer="Te ayudamos.", confidence=0.5, category="other", actions=["Pedir datos"])
cache.put("otra", otra)
check("put suma sin borrar las anteriores", cache.get(base) == RESPUESTA and cache.get("otra") == otra)
check("el archivo es JSON legible, de clave a respuesta",
      json.loads((TMP / "sub" / "cache.json").read_text(encoding="utf-8")).get(base) == RESPUESTA.model_dump())
check("no queda el archivo temporal de la escritura", not (TMP / "sub" / "cache.json.tmp").exists())


# ---------- 3. Nunca hace fallar a quien la usa ----------
roto = TMP / "roto.json"
roto.write_text("{esto no es JSON", encoding="utf-8")
check("archivo corrupto -> None, sin error", Cache(roto).get(base) is None)
Cache(roto).put(base, RESPUESTA)
check("archivo corrupto -> put lo reemplaza por uno válido", Cache(roto).get(base) == RESPUESTA)
lista = TMP / "lista.json"
lista.write_text("[1, 2]", encoding="utf-8")
check("un JSON que no es un diccionario cuenta como vacío", Cache(lista).get(base) is None)
viejo = TMP / "viejo.json"
viejo.write_text(json.dumps({base: {"answer": "", "confidence": 5, "category": "x", "actions": []}}), encoding="utf-8")
check("una respuesta que ya no cumple el contrato -> None (se vuelve a pedir)", Cache(viejo).get(base) is None)
carpeta = TMP / "es_una_carpeta"
carpeta.mkdir()
try:
    Cache(carpeta).put(base, RESPUESTA)  # escribir en una carpeta falla con OSError
    check("si no se puede escribir, put no levanta", True)
except Exception as error:
    check("si no se puede escribir, put no levanta", False, repr(error))
# Un reemplazo que falla (antivirus, disco lleno): el archivo anterior tiene que quedar entero y sin .tmp suelto.
atomico = Cache(TMP / "atomico.json")
atomico.put("vieja", RESPUESTA)
antes_atomico = atomico.path.read_bytes()
with mock.patch.object(src.cache.os, "replace", side_effect=OSError("simulado")):
    atomico.put("nueva", RESPUESTA)
check("si el reemplazo falla, el archivo anterior queda entero, y no queda el .tmp",
      atomico.path.read_bytes() == antes_atomico and not (TMP / "atomico.json.tmp").exists())
archivo = TMP / "soy_un_archivo"
archivo.write_text("x", encoding="utf-8")
try:
    Cache(archivo / "cache.json").put(base, RESPUESTA)  # la carpeta de la caché no se puede crear
    check("si la carpeta de la caché no se puede crear, put no levanta", True)
except Exception as error:
    check("si la carpeta de la caché no se puede crear, put no levanta", False, repr(error))


# ---------- 4. La CLI ----------
# Acá y no arriba: importar src.main carga el .env en este proceso. Las keys se vacían después,
# para que un main.py roto que construyera un proveedor real falle en vez de gastar una llamada.
import src.main as cli

os.environ["ANTHROPIC_API_KEY"] = os.environ["NVIDIA_API_KEY"] = ""


class Contador:
    """Un proveedor falso que responde siempre lo mismo y cuenta cuántas veces lo llamaron."""

    name = "contador"
    model = "contador-1"
    llamadas = 0

    def complete(self, messages, schema):
        type(self).llamadas += 1
        return LLMResult(text=RESPUESTA.model_dump_json(), finish="stop", provider="contador", model="contador-1",
                         prompt_tokens=10, completion_tokens=5, latency_s=0.0)


cli.PROVIDERS["contador"] = Contador
CACHE_CLI = TMP / "cache.json"


def correr(*extra):
    """Corre main() con el proveedor falso; devuelve (código, stdout)."""
    sys.argv = ["src.main", "me cobraron dos veces", "--provider", "contador", *extra]
    salida = io.StringIO()
    with contextlib.redirect_stdout(salida):
        codigo = cli.main()
    return codigo, salida.getvalue()


def metricas():
    path = TMP / "metrics.jsonl"
    return [json.loads(linea) for linea in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


primera = correr()
check("1ª corrida -> llama al modelo una vez y sale con 0", primera[0] == 0 and Contador.llamadas == 1, (primera, Contador.llamadas))
check("1ª corrida -> la respuesta queda en la caché (CACHE_PATH)",
      CACHE_CLI.exists() and len(json.loads(CACHE_CLI.read_text(encoding="utf-8"))) == 1)
segunda = correr()
check("2ª corrida, mismo ticket -> no llama al modelo", Contador.llamadas == 1, Contador.llamadas)
check("2ª corrida -> el mismo JSON en stdout y código 0", segunda == primera, (segunda, primera))
lineas = metricas()
ultima = lineas[-1] if lineas else {}
check("el acierto deja su línea: cached true, 0 tokens, costo None (modelo sin precio) y sin attempt",
      (ultima.get("cached"), ultima.get("prompt_tokens"), ultima.get("completion_tokens"), ultima.get("attempt")) == (True, 0, 0, None), ultima)
check("la llamada al modelo tiene cached null", len(lineas) == 2 and lineas[0].get("cached") is None, lineas[:1])
antes = CACHE_CLI.read_bytes() if CACHE_CLI.exists() else b""
tercera = correr("--no-cache")
check("--no-cache -> llama al modelo aunque esté guardada", tercera[0] == 0 and Contador.llamadas == 2, Contador.llamadas)
check("--no-cache -> no toca la caché", (CACHE_CLI.read_bytes() if CACHE_CLI.exists() else b"") == antes)
check("la clave de la CLI es la del ticket redactado, el prompt v3 y el modelo",
      key("me cobraron dos veces", cli.load_prompt("v3"), "contador-1") in (json.loads(antes) if antes else {}))


# ---------- 5. Que no se suba ----------
ignorado = (Path(__file__).resolve().parent.parent / ".gitignore").read_text(encoding="utf-8").splitlines()
check(".gitignore deja fuera data/cache.json (guarda respuestas en claro y el repo es público)", "data/cache.json" in ignorado)
check(".gitignore deja fuera el .tmp", "data/cache.json.tmp" in ignorado)


# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
