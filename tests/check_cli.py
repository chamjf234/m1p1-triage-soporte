"""Spec de la CLI (src/main.py) vista desde afuera, como la usaría otro programa.

Corre la CLI en un subproceso y revisa lo que ve quien la llama: código de salida, stdout
y stderr. Cuesta una llamada paga a Claude por corrida (~USD 0,0003, el camino feliz). El
resto es gratis: NVIDIA no cobra, y la key falsa, el modelo inexistente y el servidor
inalcanzable fallan antes de que el modelo genere nada.

Tarda unos 2 minutos: cada corrida de la CLI paga ~7,6 s de importar los dos SDK.

Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_cli
"""
import logging
import os
import subprocess
import sys

from pydantic import ValidationError

from src.providers import LLMResult, OutOfCredit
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


# 1. Camino feliz con cada proveedor. El ticket lleva tildes y un emoji a propósito.
for provider in ("anthropic", "nvidia"):
    r = run("Me cobraron dos veces la suscripción 😡", "--provider", provider)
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
falla_limpio("LLM_PROVIDER inválido", run("hola", LLM_PROVIDER="foo"), 2, b"LLM_PROVIDER")
# load_dotenv no pisa variables que ya existen, así que la key vacía le gana al .env.
# Con "--prompt v1" probamos gratis que un --prompt válido se acepta: si se rechazara, argparse
# cortaría antes y no aparecería "Faltan ANTHROPIC_API_KEY".
falla_limpio(
    "sin ANTHROPIC_API_KEY",
    run("hola", "--prompt", "v1", "--provider", "anthropic", ANTHROPIC_API_KEY=""),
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
r = run("hola", "--provider", "anthropic", ANTHROPIC_BASE_URL="http://127.0.0.1:9")
falla_limpio("proveedor inalcanzable", r, 1, b"Retrying request")
check("proveedor inalcanzable -> stderr dice 'ERROR anthropic: Connection'", b"ERROR anthropic: Connection" in r.stderr, r.stderr)

# 4. Lo que no se puede provocar de verdad: un refusal, un contrato incumplido 3 veces y
#    un proveedor sin crédito.
#    Corremos main() en este mismo proceso con un proveedor falso en el registro. main.py
#    no se entera: solo instancia la clase del registro y se la pasa a triage(), que usa
#    complete() (inversión de dependencias, M0L1).
# Acá y no arriba: al importarse, src.main carga el .env en ESTE proceso. Si pasara antes de
# armar ENV_BASE, los subprocesos heredarían las keys, y no notaríamos un main.py que no
# encuentra su .env.
import src.main as cli

logging.disable(logging.CRITICAL)  # los log.error de main() ensuciarían el reporte


def codigo_con(texto, finish):
    """Código de salida de main() si el modelo responde siempre `texto`, con ese finish."""

    class ProveedorFalso:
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


resultado = codigo_con("", "refusal")
check("refusal -> exit 3", resultado == 3, repr(resultado).encode())
resultado = codigo_con('{"category": "Billing"}', "stop")
check("contrato incumplido 3 veces -> exit 2", resultado == 2, repr(resultado).encode())
# OutOfCredit es un ProviderUnavailable, pero sale con 2: esperar no carga crédito.
resultado = codigo_si_levanta(OutOfCredit("anthropic: 402 billing_error (simulado)"))
check("sin crédito -> exit 2 (esperar no carga crédito)", resultado == 2, repr(resultado).encode())


# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
