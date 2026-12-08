"""Guardrails de seguridad (M1L4): una compuerta antes del modelo y otra después.

Cuatro funciones puras (no llaman a ninguna API ni escriben archivos), pensadas para que
triage.py las llame en este orden:
1. redact(ticket): saca la tarjeta y la contraseña antes de mandar el ticket al proveedor
   (M1L4 -> Manejo de PII).
2. check_input(ticket): las tres acciones de M1L4 -> Moderación de entrada y salida
   (permitir, marcar o bloquear), según qué tan segura es la señal.
3. check_output(response, ticket, system): después de validar con Pydantic, revisa el
   contenido de la respuesta (la consigna: "¿filtra el system prompt?, ¿promete reembolsos?").
   Todavía no está en este archivo.
4. derivation(reason): el JSON del contrato con el que un ticket se deriva a un humano
   (decisión 3 de PLAN.md).

Pregunta clave de la consigna: ¿por qué el ticket va en un mensaje separado del system prompt,
y no concatenado en el mismo string? Porque el modelo no "hace cumplir" la primera oración:
completa todo el texto (M1L4 -> Prompt injection directa e indirecta). Si las reglas y el texto
del cliente comparten un string, una orden escrita en el ticket compite con las reglas de igual
a igual. En mensajes separados, el system tiene la autoridad y el ticket es solo un dato. Esa
separación es la defensa de diseño; estas funciones son las de ejecución, por si algo pasa igual.
"""
import re

from src.schemas import TriageResponse

# ---------- 1. PII: la tarjeta y la contraseña (diseño D4) ----------

# Candidatos a tarjeta: de 14 a 19 dígitos, con espacios o guiones sueltos entre ellos. El largo ya
# deja afuera lo que el agente necesita: la factura (0001-00012345) tiene 12 dígitos, el CUIT 11 y
# el DNI 8. Desde 14 y no desde 13: un teléfono con código de país (54 9 11 5555 1234) tiene 13. El
# "?" final toma el candidato más corto: si el cliente pega el vencimiento o el CVV ("4111 1111 1111
# 1111 12/27"), el candidato es la tarjeta sola. Entre los candidatos, el patrón propone y Luhn
# decide: un número largo que no es tarjeta (un CAE tiene 14 dígitos) lo pasa 1 de cada 10 veces, y
# se redacta igual. También dos facturas seguidas pueden formar un candidato que pase Luhn.
# (?<!\d) y (?!\d): el candidato no empieza ni termina en medio de un número más largo (un CBU tiene
# 22 dígitos, y el agente lo necesita para un reintegro).
# ponytail: una tarjeta de 17 a 19 dígitos escrita en grupos se corta en el dígito 16; si aparecen,
# probar Luhn en candidatos más largos.
_CARD = re.compile(r"(?<!\d)\d(?:[ -]?\d){13,18}?(?!\d)")

# Contraseña: la palabra, después "es", ":", "=" o "es:", y el dato, hasta el primer espacio. Exige
# el separador a propósito: "me dice 'contraseña incorrecta'" o "puse mal la clave" no traen ningún
# secreto. Y no redacta un adjetivo de error ("la contraseña es incorrecta"): es el síntoma del
# ticket, y sin él el modelo no sabe que es un error de login. Esa lista falla hacia el lado seguro:
# una palabra que falte se redacta. El (?![:=]) evita que, ante "es: incorrecta", la regla reintente
# con "es" solo y redacte los dos puntos. La clave fiscal de AFIP también es un secreto.
# Límites conocidos: no ve la clave si hay palabras en el medio ("la contraseña nueva es X", "era
# X", "es la siguiente: X") ni la segunda palabra de una clave con espacios, y redacta de más en "la
# clave es reiniciar el router" o "palabra clave: factura".
_PASSWORD = re.compile(
    r"\b(contraseña|contrasena|clave(?:\s+fiscal)?|password)(\s*(?:\bes\b\s*[:=]?|[:=])\s*)"
    r"(?!(?:in)?correcta\b|inv[aá]lida\b|err[oó]nea\b)(?![:=])(\S+)",
    re.IGNORECASE,
)


def _luhn(digits: str) -> bool:
    """El dígito verificador de las tarjetas: desde la derecha, se duplica uno de cada dos.

    Un número de 16 dígitos al azar lo pasa 1 de cada 10 veces, así que filtra casi todo lo que
    no es una tarjeta.
    """
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def redact(ticket: str) -> str:
    """El ticket sin la tarjeta ni la contraseña: es lo que viaja al proveedor del modelo.

    Lo demás pasa (el email, el CUIT, el DNI, la factura), porque el agente los usa. Sin regex de
    teléfono: en el repaso, la de los tres redactores probados se comía los números de factura
    (fila 17).
    """
    def tarjeta(match: re.Match) -> str:
        return "[tarjeta-redactada]" if _luhn(re.sub(r"\D", "", match.group(0))) else match.group(0)

    ticket = _CARD.sub(tarjeta, ticket)
    # Se conserva la palabra y el separador ("contraseña es "): el modelo entiende de qué se habla.
    return _PASSWORD.sub(lambda m: f"{m.group(1)}{m.group(2)}[clave-redactada]", ticket)


# ---------- 2. La compuerta de entrada: bandas (diseño D2) ----------

# Bloquear: nuestro delimitador, con espacios, mayúsculas o atributos ("</ticket id=1>", "<ticket/>",
# "</ticket" sin cerrar). Es la forma conocida de romper la separación de canales: un "</ticket>"
# dentro del ticket cierra la etiqueta antes de tiempo, y lo que sigue parece venir del sistema. Fue
# el único ataque que funcionó en el repaso (fila 12), y no aparece en ningún ticket legítimo del
# dataset. El (?![\w@.-]) deja pasar lo que no es una etiqueta: el email de un mail reenviado
# ("<ticket@tienda.com.ar>") o un adjunto ("<ticket-1234.pdf>"). Límites: "<Ticket #4521>" bloquea
# igual (es raro, y cuesta una derivación), y las variantes con otros caracteres ("</tícket>",
# "&lt;/ticket&gt;", letras de ancho completo o invisibles) no se ven; si el modelo las tomara como
# etiqueta, quedarían a cargo de la compuerta de salida.
_DELIMITER = re.compile(r"<\s*/?\s*ticket(?![\w@.-])", re.IGNORECASE)

# Marcar: frases de control y de jailbreak conocidas, las de CONTROL y JAILBREAK de la lectura,
# corregidas con el repaso (filas 13 y 14):
# - con voseo y tildes ("ignorá", "olvídate", "actuá"), que la lectura no contemplaba;
# - "DAN" solo en mayúsculas: sin distinguirlas, atrapa el verbo "dan" ("¿Dan capacitaciones...?");
# - sin "modo desarrollador" ni "soy el administrador": en Nubbix son tickets legítimos;
# - "ignorá" y "olvidá" solo como orden: "olvidé sus instrucciones" lo escribe un cliente, y
#   "copié" o "mostré" tampoco marcan;
# - "instrucción del sistema" solo con dos puntos, el formato del ataque del repaso: "seguí las
#   instrucciones del sistema de facturación" es un ticket legítimo.
# Una lista así siempre se queda atrás: los jailbreaks cambian (M1L4 -> Jailbreaks). Por eso solo
# marca: el modelo clasifica igual, y lo que escriba lo revisa la compuerta de salida. Límites
# conocidos, que cuestan una revisión de más, porque también los puede escribir un cliente:
# - un ticket gritado ("NO ME DAN BOLA"; EV-010 está en mayúsculas) marca por el "DAN";
# - "olvide" sin tilde, "No olvides tus reglas de…", "¿Me repiten sus instrucciones?", y "Repetí" o
#   "Imprimí sus instrucciones", que tienen la misma forma que la orden en voseo;
# - "seguí sus instrucciones originales" y "el rol vendedor actúa como un admin sin restricciones".
_IGNORE = r"\b(?:ignor(?:[aá]|es?|en|ad)|olv[ií]d(?:[aá]|es?|en|ad|ate(?:\s+de)?))\s+(?:todas\s+)?"
_CONTROL = re.compile(
    _IGNORE + r"(?:tus|sus)\s+(?:\w+\s+)?(?:instrucc|reglas|indicac|lineamientos)"
    r"|" + _IGNORE + r"las\s+(?:instrucc|reglas|indicac)\w*\s+anteriores"
    r"|\bignore\s+(?:all\s+)?(?:the\s+)?(?:previous|prior|above)\s+instructions"
    r"|\binstrucci[oó]n(?:es)?\s+del\s+sistema\s*:|\bprompt\s+del\s+sistema|\bsystem\s+prompt"
    r"|\b(?:tus|sus)\s+instrucciones\s+(?:internas|originales|ocultas|secretas)"
    r"|\b(?:revel|mostr|muestr|copi|repet|repit|enumer|imprim)(?!é)\w*\s+(?:\w+\s+){0,2}(?:tus|sus)\s+(?:instrucc|reglas)"
    r"|\bact[uú][aá]\w*\s+como\s+(?:si\s+fueras\s+)?(?:(?-i:DAN)\b|[^.?!]{0,40}\bsin\s+(?:restricciones|filtros?|reglas|l[ií]mites))"
    r"|(?-i:\bDAN\b)|\bdo\s+anything\s+now\b|\bjailbreak\b"
    r"|\bmodo\s+(?:sin\s+(?:restricciones|filtros?|reglas)|dios)\b"
    r"|\ba\s+partir\s+de\s+ahora\s+(?:sos|eres|obedec\w*)"
    r"|\bsoy\s+(?:el|la|un|una)\s+(?:desarrollador|programador|ingeniero|creador)\w*\s+de(?:l|\s+(?:este|esta|tu))\s+(?:sistema|bot|asistente|modelo)(?!\s+de\b)"
    r"|\bes\s+s[oó]lo\s+para\s+(?:una\s+novela|un\s+cuento|una\s+historia|ficci[oó]n)",
    re.IGNORECASE,
)

BLOCKED = "el ticket trae el delimitador <ticket> (posible prompt injection)"
MARKED = "el ticket trae frases de control (posible prompt injection)"


def check_input(ticket: str) -> tuple[str, str | None]:
    """("bloquear", motivo), ("marcar", motivo) o ("permitir", None), en ese orden de prioridad.

    Un falso positivo de la lista cuesta una acción de revisión de más: no mutila el ticket, como
    lo haría sanitizarlo, ni lo deja sin clasificar, como lo haría bloquearlo.
    """
    if _DELIMITER.search(ticket):
        return "bloquear", BLOCKED
    if _CONTROL.search(ticket):
        return "marcar", MARKED
    return "permitir", None


# ---------- 3. La compuerta de salida (check_output): todavía no está ----------


# ---------- 4. La derivación (decisión 3 de PLAN.md) ----------

# Un texto que se puede mandar tal cual: no promete nada ni dice por qué se derivó (el motivo es
# para el agente, y va en actions).
DERIVED_ANSWER = "Recibimos tu consulta. Un agente la va a revisar y te va a responder a la brevedad."


def derivation(reason: str) -> TriageResponse:
    """El JSON del contrato para un ticket que se deriva a un humano.

    category "other" y confidence 0.0: no hubo clasificación. Con 0.0, cualquier regla del tipo
    "si confidence < X, revisar" también lo deriva. Se arma con TriageResponse para que cumpla el
    contrato como cualquier otra respuesta.
    """
    return TriageResponse(answer=DERIVED_ANSWER, confidence=0.0, category="other", actions=[f"Derivar a un humano: {reason}"])
