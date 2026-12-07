"""Spec de src/triage.py: valida, reintenta con el error y falla con errores tipados.

No llama a ninguna API: usa un proveedor falso que devuelve respuestas guionadas. Así se
prueba la LÓGICA de reintentos gratis, rápido y siempre igual (un LLM real no falla a pedido).

Correr desde la carpeta M1P1 (con el .venv activado):
    python -m tests.check_triage
"""
import logging
import sys

try:
    from src.providers import LLMResult
    from src.schemas import TriageResponse
    from src.triage import MAX_ATTEMPTS, ContractError, InvalidTicketError, ModelRefusal, triage
except ImportError as error:
    sys.exit(f"Todavía no existe lo que esta spec importa:\n  {error}")

# triage.py registra cada intento con logging. Acá esos avisos son esperables, así que los
# apagamos para que el reporte se lea limpio.
logging.disable(logging.CRITICAL)

VALIDA = '{"answer": "Revisamos el doble cobro.", "confidence": 0.9, "category": "billing", "actions": ["Verificar cargos"]}'
MAYUSCULA = VALIDA.replace('"billing"', '"Billing"')  # JSON bien formado que viola el contrato
TRUNCADA = VALIDA[:40]  # JSON roto, como cuando se acaba max_tokens
CUATRO_ERRORES = '{"answer": "", "confidence": 5, "category": "x", "actions": [""]}'  # rompe los 4 campos
PROMPT = {"system": "Clasifica el ticket.", "user": "<ticket>\n{ticket}\n</ticket>"}
TICKET = "me cobraron dos veces"
AVISO = "Tu respuesta anterior"


class FakeProvider:
    """Devuelve las respuestas en orden (la última se repite) y anota lo que recibió.

    Cada respuesta es un texto (el modelo terminó normal: finish="stop") o una tupla
    (texto, finish) para simular un corte por largo o un refusal.
    """

    def __init__(self, *respuestas):
        self.respuestas = respuestas
        self.systems = []  # system prompt de cada llamada, en orden
        self.users = []  # mensaje del usuario de cada llamada
        self.schemas = []  # schema que pidió triage en cada llamada

    def complete(self, messages, schema):
        # Guardamos el string tal como llegó en ESTA llamada: si triage lo cambia después,
        # el registro no se altera (los str de Python son inmutables).
        self.systems.append(messages[0]["content"])
        self.users.append(messages[1]["content"])
        self.schemas.append(schema)
        respuesta = self.respuestas[min(len(self.systems), len(self.respuestas)) - 1]
        texto, finish = respuesta if isinstance(respuesta, tuple) else (respuesta, "stop")
        return LLMResult(text=texto, finish=finish, provider="fake", model="fake",
                         prompt_tokens=1, completion_tokens=1, latency_s=0.0)


resultados = []  # lista de (nombre_del_caso, paso_bien: bool)


def check(nombre, ok):
    resultados.append((nombre, bool(ok)))


def levanta(error_esperado, fake, ticket=TICKET):
    """True si triage() levanta ese error. Cualquier otra excepción NO se atrapa a
    propósito: si aparece, triage está fallando de una forma que main.py no espera."""
    try:
        triage(ticket, fake, PROMPT)
    except error_esperado:
        return True
    return False


# 1. Válida de entrada: una sola llamada, sin aviso y con el schema del contrato.
fake = FakeProvider(VALIDA)
respuesta = triage(TICKET, fake, PROMPT)
check("válida al primer intento -> devuelve la respuesta", respuesta.category == "billing")
check("válida al primer intento -> 1 llamada", len(fake.systems) == 1)
check("válida al primer intento -> sin aviso de error", AVISO not in fake.systems[0])
check("pide el schema generado desde TriageResponse", fake.schemas[0] == TriageResponse.model_json_schema())
check("el ticket llega al modelo", TICKET in fake.users[0])

# 2. Inválida y después válida: reintenta UNA vez, con el error compacto en el system.
fake = FakeProvider(MAYUSCULA, VALIDA)
triage(TICKET, fake, PROMPT)
check("inválida y luego válida -> 2 llamadas", len(fake.systems) == 2)
check("el 2º intento lleva el aviso en el system", AVISO in fake.systems[1])
check("el aviso nombra el campo que falló ('category: ...')", "category:" in fake.systems[1])
check("el aviso no copia la salida del modelo ('Billing')", "Billing" not in fake.systems[1])
check("el aviso no trae la URL de la doc de Pydantic", "errors.pydantic.dev" not in fake.systems[1])
check("el mensaje del usuario no cambia entre intentos", fake.users[0] == fake.users[1])

# 3. Cortada por largo (finish="length"): reintenta pidiendo una respuesta más breve.
fake = FakeProvider((TRUNCADA, "length"), VALIDA)
triage(TICKET, fake, PROMPT)
check("cortada por largo -> reintenta y se recupera", len(fake.systems) == 2)
check("cortada por largo -> el aviso pide una respuesta más breve", "más breve" in fake.systems[1])
check("cortada por largo -> el aviso no trae el error de parseo", "EOF" not in fake.systems[1])

# 4. Siempre inválida: ContractError después de exactamente MAX_ATTEMPTS llamadas.
fake = FakeProvider(MAYUSCULA)
check("siempre inválida -> ContractError", levanta(ContractError, fake))
check(f"siempre inválida -> exactamente {MAX_ATTEMPTS} llamadas", len(fake.systems) == MAX_ATTEMPTS)
check("el aviso no se acumula (1 por system prompt)", fake.systems[-1].count(AVISO) == 1)

# 5. Cuatro errores a la vez: el aviso se queda con los 3 primeros.
fake = FakeProvider(CUATRO_ERRORES, VALIDA)
triage(TICKET, fake, PROMPT)
check("4 errores -> el aviso nombra los 3 primeros campos", all(f"{c}:" in fake.systems[1] for c in ("answer", "confidence", "category")))
check("4 errores -> el aviso no nombra el 4º (actions)", "actions" not in fake.systems[1])

# 6. Refusal: ModelRefusal sin reintentar.
fake = FakeProvider(("", "refusal"))
check("refusal -> ModelRefusal", levanta(ModelRefusal, fake))
check("refusal -> 1 sola llamada, sin reintento", len(fake.systems) == 1)

# 7. Ticket vacío: InvalidTicketError sin gastar ni una llamada.
fake = FakeProvider(VALIDA)
check("ticket vacío -> InvalidTicketError", levanta(InvalidTicketError, fake, ticket="   "))
check("ticket vacío -> 0 llamadas", len(fake.systems) == 0)

# 8. El orden de las decisiones: un refusal gana aunque el texto valide, y lo que valida
#    se usa aunque el modelo no haya terminado con "stop".
fake = FakeProvider((VALIDA, "refusal"))
check("refusal con JSON válido -> igual ModelRefusal", levanta(ModelRefusal, fake))
for finish in ("length", "other"):
    fake = FakeProvider((VALIDA, finish))
    check(f"finish={finish} con JSON válido -> la usa, 1 llamada",
          triage(TICKET, fake, PROMPT).category == "billing" and len(fake.systems) == 1)


# ---------- Reporte ----------
for nombre, ok in resultados:
    print(("  OK    " if ok else "  FALLA ") + nombre)

fallas = sum(not ok for _, ok in resultados)
print(f"\n{len(resultados) - fallas}/{len(resultados)} casos OK")
sys.exit(1 if fallas else 0)
