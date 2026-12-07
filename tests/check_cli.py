"""Spec de la CLI (src/main.py) vista desde afuera, como la usaría otro programa.

Corre la CLI en un subproceso y revisa lo que ve quien la llama: código de salida, stdout
y stderr. Cuesta una llamada paga a Claude por corrida (~USD 0,0003, el camino feliz con
la cadena). El resto es gratis: NVIDIA no cobra, y la key falsa, el modelo inexistente y el
servidor inalcanzable fallan antes de que el modelo genere nada.

Tarda unos 2 minutos y medio: cada corrida de la CLI paga ~7,6 s de importar los dos SDK, y
las dos con Claude inalcanzable esperan además los reintentos de su SDK.

Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_cli
"""
import logging
import os
import subprocess
import sys

from pydantic import ValidationError

from src.providers import LLMResult, OutOfCredit, ProviderUnavailable
from src.schemas import TriageResponse

# Entorno "real": sin PYTHONIOENCODING ni PYTHONUTF8. Algunas terminales (y las
# herramientas de Claude) los traen puestos y esconden el problema de codificación de
# Windows (hallazgo 1 de la verificación).
ENV_BASE = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}

resultados = []  # lista de (nombre_del_caso, paso_bien: bool)


def check(nombre, ok, detalle=b""):
    resultados.append((nombre if ok else f"{nombre}  -> {detalle[-300:]!r}", bool(ok)))


def run(*args, **env):
    """Corre la CLI con estos argumentos y variables de entorno extra; devuelve bytes crudos."""
    return subprocess.run(
        [sys.executable, "-m", "src.main", *args],
        env={**ENV_BASE, **env},
        capture_output=True,
        timeout=180,
    )


def falla_limpio(nombre, r, codigo, motivo):
    """Un error esperado: el código de salida justo, stdout vacío, nada de traceback, y el
    motivo esperado en stderr.

    El motivo importa porque varios errores comparten el código 2: sin él, un caso podría
    pasar por OTRO camino. Pasó al escribir esta spec: con una key inválida, "modelo
    inexistente" salía con 2, pero por el 401 y no por el 404 que quería probar.
    """
    check(f"{nombre} -> exit {codigo}", r.returncode == codigo, r.stderr)
    check(f"{nombre} -> stdout vacío", r.stdout == b"", r.stdout)
    check(f"{nombre} -> sin traceback", b"Traceback" not in r.stderr, r.stderr)
    check(f"{nombre} -> stderr dice {motivo.decode()!r}", motivo in r.stderr, r.stderr)


# 1. Camino feliz. El ticket lleva tildes y un emoji a propósito.
#    - "cadena": anthropic,nvidia SIN key de NVIDIA. Responde Claude, y NVIDIA ni se
#      construye (hallazgo 15 de la verificación). Es la única llamada paga de la spec.
#    - "nvidia": --provider nvidia, solo NVIDIA (gratis).
for provider, args, env in [
    ("cadena", (), {"LLM_PROVIDERS": "anthropic,nvidia", "NVIDIA_API_KEY": ""}),
    ("nvidia", ("--provider", "nvidia"), {}),
]:
    r = run("Me cobraron dos veces la suscripción 😡", *args, **env)
    check(f"{provider} -> exit 0", r.returncode == 0, r.stderr)
    check(f"{provider} -> stdout es ASCII puro", r.stdout.isascii(), r.stdout)
    check(f"{provider} -> una sola línea", r.stdout.count(b"\n") == 1, r.stdout)
    try:
        TriageResponse.model_validate_json(r.stdout)
        check(f"{provider} -> cumple el contrato", True)
    except ValidationError as error:
        check(f"{provider} -> cumple el contrato", False, str(error).encode())
    check(f"{provider} -> stderr registra la llamada", b"tokens in=" in r.stderr, r.stderr)
check("nvidia -> stderr sin 'nvidia/nvidia/'", b"nvidia/nvidia/" not in r.stderr, r.stderr)

# 2. Errores que se detectan ANTES de llamar al modelo -> exit 2. Los motivos van en ASCII:
#    en Windows, stderr hacia un pipe sale en cp1252, y "vacío" no sería b"vac\xc3\xado".
falla_limpio("ticket vacío", run("   "), 2, b"El ticket est")
falla_limpio("--prompt inexistente", run("hola", "--prompt", "v9"), 2, b"v9")
falla_limpio("LLM_PROVIDERS inválido", run("hola", LLM_PROVIDERS="anthropic,foo"), 2, b"LLM_PROVIDERS")
# load_dotenv no pisa variables que ya existen, así que la key vacía le gana al .env.
# Con "--prompt v1" probamos gratis que un --prompt válido se acepta: si se rechazara, argparse
# cortaría antes y no aparecería "Faltan ANTHROPIC_API_KEY".
falla_limpio(
    "sin ANTHROPIC_API_KEY",
    run("hola", "--prompt", "v1", "--provider", "anthropic", ANTHROPIC_API_KEY=""),
    2,
    b"Faltan ANTHROPIC_API_KEY",
)

# La cadena por defecto: la que se usa cuando LLM_PROVIDERS no está definida o está vacía (y
# python-dotenv deja "" si la línea no tiene valor). Fija que Claude va primero: sin su key,
# falla antes de llegar a la red, y gratis.
falla_limpio(
    "LLM_PROVIDERS vacía -> cadena por defecto, Claude primero",
    run("hola", LLM_PROVIDERS="", ANTHROPIC_API_KEY="", NVIDIA_API_KEY=""),
    2,
    b"Faltan ANTHROPIC_API_KEY",
)

# 3. Errores de la API, sin costo: fallan antes de que el modelo genere nada.
r = run("hola", "--provider", "anthropic", ANTHROPIC_API_KEY="sk-ant-falsa")
falla_limpio("key inválida", r, 2, b"401")
check("key inválida -> stderr sin 'HTTP Request' (la librería HTTP queda en WARNING)", b"HTTP Request" not in r.stderr, r.stderr)
falla_limpio("modelo inexistente", run("hola", "--provider", "anthropic", ANTHROPIC_MODEL="claude-no-existe"), 2, b"404")
# En 127.0.0.1:9 no escucha nadie. El SDK reintenta 2 veces con backoff (~8 s en Windows) y
# se rinde. Su aviso de reintento en stderr prueba dos cosas: que reintentó, y que el
# logging de main.py deja ver los avisos INFO del SDK.
#
# Va con LLM_PROVIDERS fijo: sin él, el caso de abajo ("sin fallback") dependería del .env, y un
# main.py donde la variable le gana al flag pasaría la spec.
r = run("hola", "--provider", "anthropic", ANTHROPIC_BASE_URL="http://127.0.0.1:9", LLM_PROVIDERS="anthropic,nvidia")
falla_limpio("proveedor inalcanzable", r, 1, b"Retrying request")
check("proveedor inalcanzable -> stderr dice 'ERROR anthropic: Connection'", b"ERROR anthropic: Connection" in r.stderr, r.stderr)
# --provider deja la cadena en un solo proveedor: aunque NVIDIA esté en LLM_PROVIDERS, no
# hay fallback (diseño §5). Las evals lo necesitan: no pueden mezclar dos modelos (D4).
check("proveedor inalcanzable con --provider -> sin fallback a NVIDIA", b"fallback" not in r.stderr, r.stderr)
# El fallback real, gratis: con la cadena, el mismo Claude inalcanzable pasa a NVIDIA, que
# no cobra. Recién cuando el SDK de anthropic se rinde, después de sus reintentos.
r = run("No puedo entrar a mi cuenta", LLM_PROVIDERS="anthropic,nvidia", ANTHROPIC_BASE_URL="http://127.0.0.1:9")
check("fallback real -> exit 0", r.returncode == 0, r.stderr)
check("fallback real -> stderr avisa el fallback", b"WARNING fallback: anthropic" in r.stderr, r.stderr)
# Claude en 127.0.0.1:9 nunca llega a registrar un intento: esa línea solo puede venir de NVIDIA.
check("fallback real -> respondió NVIDIA", b"intento 1/3 |" in r.stderr, r.stderr)

# 4. Lo que no se puede provocar de verdad: un refusal, un contrato incumplido 3 veces, un
#    proveedor sin crédito y los errores de una cadena.
#    Corremos main() en este mismo proceso con un proveedor falso en el registro. main.py
#    no se entera: le pasa la clase del registro a triage(), que la construye y usa
#    name, model y complete() (inversión de dependencias, M0L1).
# Acá y no arriba: al importarse, src.main carga el .env en ESTE proceso. Si pasara antes de
# armar ENV_BASE, los subprocesos heredarían las keys, y no notaríamos un main.py que no
# encuentra su .env.
import src.main as cli

logging.disable(logging.CRITICAL)  # los log.error de main() ensuciarían el reporte
# Sin keys: si un main.py roto construyera un proveedor real, fallaría al construirse en vez
# de gastar una llamada.
os.environ["ANTHROPIC_API_KEY"] = os.environ["NVIDIA_API_KEY"] = ""


def codigo_con(texto, finish):
    """Código de salida de main() si el modelo responde siempre `texto`, con ese finish."""

    class ProveedorFalso:
        name = model = "falso"  # triage los pone en cada registro de métricas

        def complete(self, messages, schema):
            return LLMResult(text=texto, finish=finish, provider="falso", model="falso",
                             prompt_tokens=0, completion_tokens=0, latency_s=0.0)

    cli.PROVIDERS["falso"] = ProveedorFalso
    sys.argv = ["src.main", "hola", "--provider", "falso"]
    try:
        return cli.main()
    except (Exception, SystemExit) as error:  # una excepción cuenta como FALLA, sin cortar la spec
        return repr(error)


def proveedor_que_levanta(excepcion):
    """Una clase de proveedor falso cuyo complete() siempre levanta `excepcion`."""

    class Falso:
        name = model = "falso"  # triage los pone en cada registro de métricas

        def complete(self, messages, schema):
            raise excepcion

    return Falso


def codigo_si_levanta(excepcion):
    """Código de salida de main() si el proveedor levanta siempre `excepcion`."""
    cli.PROVIDERS["falso"] = proveedor_que_levanta(excepcion)
    sys.argv = ["src.main", "hola", "--provider", "falso"]
    try:
        return cli.main()
    except (Exception, SystemExit) as error:  # una excepción cuenta como FALLA, sin cortar la spec
        return repr(error)


def codigo_con_cadena(*excepciones):
    """Código de salida de main() sin --provider, con una cadena de proveedores falsos que
    levantan, en orden, estas excepciones. El fallback recorre la cadena y gana la última."""
    nombres = []
    for i, excepcion in enumerate(excepciones):
        cli.PROVIDERS[f"falso{i}"] = proveedor_que_levanta(excepcion)
        nombres.append(f"falso{i}")
    os.environ["LLM_PROVIDERS"] = ", ".join(nombres)  # con espacio: fija el .strip() de main.py
    sys.argv = ["src.main", "hola"]
    try:
        return cli.main()
    except (Exception, SystemExit) as error:  # una excepción cuenta como FALLA, sin cortar la spec
        return repr(error)


class Juntar(logging.Handler):
    """Guarda los mensajes ERROR que llegan al logger raíz, en vez de imprimirlos."""

    def __init__(self):
        super().__init__(level=logging.ERROR)
        self.mensajes = []

    def emit(self, record):
        self.mensajes.append(record.getMessage())


def errores_registrados(excepcion):
    """Mensajes ERROR que registra main() si el proveedor levanta siempre `excepcion`."""
    juntar = Juntar()
    raiz = logging.getLogger()
    guardados = raiz.handlers[:]
    # Solo nuestro handler: main() ya le puso el suyo a stderr en los casos de arriba, y con
    # el logging prendido ese handler ensuciaría el reporte.
    raiz.handlers = [juntar]
    logging.disable(logging.NOTSET)  # lo prende solo este caso: el resto de la sección lo mantiene apagado
    try:
        codigo_si_levanta(excepcion)
    finally:
        logging.disable(logging.CRITICAL)
        raiz.handlers = guardados
    return juntar.mensajes


resultado = codigo_con("", "refusal")
check("refusal -> exit 3", resultado == 3, repr(resultado).encode())
resultado = codigo_con('{"category": "Billing"}', "stop")
check("contrato incumplido 3 veces -> exit 2", resultado == 2, repr(resultado).encode())
# OutOfCredit es un ProviderUnavailable, pero sale con 2: esperar no carga crédito.
resultado = codigo_si_levanta(OutOfCredit("anthropic: 402 billing_error (simulado)"))
check("sin crédito -> exit 2 (esperar no carga crédito)", resultado == 2, repr(resultado).encode())
# La causa la dice main(), no el proveedor: con un 402, NVIDIA solo dice "Error code: 402". El
# texto simulado no trae "sin crédito" a propósito: si el check pasa, lo puso main().
mensajes = errores_registrados(OutOfCredit("anthropic: 402 billing_error (simulado)"))
check("sin crédito -> registra un ERROR que dice 'sin crédito'", any("sin crédito" in m for m in mensajes), repr(mensajes).encode())
# Si hubo fallback, el código de salida es el del ÚLTIMO error (diseño §4).
resultado = codigo_con_cadena(OutOfCredit("sin crédito"), ProviderUnavailable("caído"))
check("cadena: sin crédito y después caído -> exit 1 (el del último)", resultado == 1, repr(resultado).encode())
resultado = codigo_con_cadena(ProviderUnavailable("caído"), OutOfCredit("sin crédito"))
check("cadena: caído y después sin crédito -> exit 2 (el del último)", resultado == 2, repr(resultado).encode())


# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
