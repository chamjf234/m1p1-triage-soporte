"""Especificación ejecutable de src/schemas.py: define QUÉ debe cumplir el contrato.

No es la solución: tu trabajo es escribir src/schemas.py hasta que esto pase entero.

Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_schemas

¿Por qué `python -m tests.check_schemas` y no `python tests/check_schemas.py`?
Con -m, Python agrega la carpeta ACTUAL (M1P1) a sys.path, así que `import src.schemas`
encuentra la carpeta src/. Si corrés el archivo directo, Python agrega tests/ en su
lugar y el import falla con "No module named 'src'".

¿Por qué un script con asserts y no pytest? Por la misma razón que la consigna pide que
el runner de evals sea un script simple: no agregamos un framework por 15 chequeos. Si
el proyecto crece, pasar esto a pytest es casi copiar y pegar.

Qué tiene que exponer src/schemas.py (estos nombres los fija esta spec; si preferís
otros, cambialos en los dos lados):
    CATEGORIES      -> colección con las 4 categorías válidas (única fuente de verdad)
    TriageResponse  -> modelo Pydantic con answer, confidence, category y actions
"""
import sys

from pydantic import ValidationError

# Si schemas.py todavía está vacío, el import falla. Damos un mensaje claro en vez del
# traceback, para que se entienda que el problema es "falta implementar" y no un bug.
try:
    from src.schemas import CATEGORIES, TriageResponse
except ImportError as error:
    sys.exit(f"Todavía no existe lo que esta spec importa de src/schemas.py:\n  {error}")


# Un ejemplo válido que reutilizamos: cada caso de falla parte de este dict y rompe
# UNA sola cosa. Así, si un caso falla, sabés exactamente qué regla no está cubierta.
VALIDO = {
    "answer": "Lamentamos el doble cobro. Ya derivamos tu caso para gestionar el reintegro.",
    "confidence": 0.92,
    "category": "billing",
    "actions": ["Verificar cargos duplicados en la pasarela", "Emitir reintegro de un cargo"],
}

BORRAR = object()  # marcador único para "sacá este campo": ningún valor real es igual a él

resultados = []  # lista de (nombre_del_caso, paso_bien: bool)


def con(**cambios):
    """Copia de VALIDO con algunos campos cambiados (o borrados si el valor es BORRAR)."""
    datos = {**VALIDO, **cambios}  # dict nuevo: nunca modificamos VALIDO por accidente
    return {k: v for k, v in datos.items() if v is not BORRAR}



def debe_pasar(nombre, datos):
    """El contrato tiene que ACEPTAR estos datos."""
    try:
        # model_validate recibe un dict; model_validate_json recibe el string crudo del LLM.
        if isinstance(datos, str):
            TriageResponse.model_validate_json(datos)
        else:
            TriageResponse.model_validate(datos)
        resultados.append((nombre, True))
    except ValidationError as error:
        resultados.append((f"{nombre}  -> rechazado y no debía: {error.errors()[0]['msg']}", False))


def debe_fallar(nombre, datos):
    """El contrato tiene que RECHAZAR estos datos, y con ValidationError.

    Que el tipo de error sea SIEMPRE ValidationError importa para el paso 3 (retry):
    tu main.py va a poder atrapar un único tipo de excepción, tanto si el modelo devolvió
    un JSON roto como si devolvió un JSON bien formado pero que viola el contrato.
    """
    try:
        if isinstance(datos, str):
            TriageResponse.model_validate_json(datos)
        else:
            TriageResponse.model_validate(datos)
        resultados.append((f"{nombre}  -> aceptado y debía rechazarse", False))
    except ValidationError:
        resultados.append((nombre, True))
    # Cualquier otra excepción (TypeError, KeyError...) NO se atrapa a propósito: si
    # aparece, el contrato está fallando de una forma que el retry no va a saber manejar.


# ---------- Única fuente de verdad ----------
# set() para no exigir un orden ni un tipo concreto (tupla, lista, Enum...): eso es tu decisión.
resultados.append((
    "CATEGORIES tiene exactamente billing, technical, account y other",
    set(CATEGORIES) == {"billing", "technical", "account", "other"},
))

# ---------- Casos que deben PASAR ----------
debe_pasar("ejemplo válido completo", VALIDO)
for categoria in ("billing", "technical", "account", "other"):
    debe_pasar(f"category={categoria!r}", con(category=categoria))
debe_pasar("confidence en el borde inferior (0.0)", con(confidence=0.0))
debe_pasar("confidence en el borde superior (1.0)", con(confidence=1.0))
# En JSON, 1 y 1.0 son el mismo número: el modo estricto no debe rechazar el entero.
debe_pasar("confidence entera (1)", con(confidence=1))
# DECISIÓN DE DISEÑO (puede ser otra): permitimos actions=[] porque hay tickets "other"
# (por ejemplo, una consulta comercial) donde el agente humano no tiene que hacer nada
# más que enviar la respuesta. Si decidís exigir al menos una acción, pasá este caso a
# debe_fallar y explicá el porqué en el README.
debe_pasar("actions vacía", con(actions=[]))
# Así llega la salida real de un LLM: un string. Tiene que validarse sin json.loads previo.
debe_pasar(
    "JSON crudo en string",
    '{"answer": "Hola", "confidence": 0.5, "category": "other", "actions": []}',
)

# ---------- Casos que deben FALLAR ----------
# Variantes que un LLM devuelve de verdad cuando no se le pone un límite:
debe_fallar("category con mayúscula ('Billing')", con(category="Billing"))
debe_fallar("category en español ('facturacion')", con(category="facturacion"))
debe_fallar("category vacía", con(category=""))
debe_fallar("confidence > 1 (1.3)", con(confidence=1.3))
debe_fallar("confidence < 0 (-0.1)", con(confidence=-0.1))
debe_fallar("confidence como porcentaje (92)", con(confidence=92))
# Modo estricto: en el modo por defecto, Pydantic convierte estos dos en 1.0 y 0.9 sin avisar.
debe_fallar("confidence booleana (true)", con(confidence=True))
debe_fallar("confidence como texto ('0.9')", con(confidence="0.9"))
debe_fallar("falta answer", con(answer=BORRAR))
debe_fallar("falta category", con(category=BORRAR))
debe_fallar("answer vacía", con(answer=""))
debe_fallar("actions como string en vez de lista", con(actions="Emitir reintegro"))
debe_fallar("actions con un elemento vacío", con(actions=["Emitir reintegro", ""]))
# Los dos fallos de formato más comunes de los LLMs:
debe_fallar(
    "JSON envuelto en ```json ... ```",
    '```json\n{"answer": "Hola", "confidence": 0.5, "category": "other", "actions": []}\n```',
)
debe_fallar("JSON truncado (se cortó por max_tokens)", '{"answer": "Hola", "confidence": 0.')


# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
# Exit code distinto de 0 si algo falló: así otro script (o CI) se entera sin leer el texto.
sys.exit(1 if fallas else 0)
