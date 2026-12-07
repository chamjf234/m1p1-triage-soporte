"""Contrato de salida del servicio de triage (M1L3).

Este archivo define la FORMA exacta de lo que devuelve la CLI:
    {answer, confidence, category, actions}

Es lo primero que se construye porque todo lo demás depende de él:
- triage.py lo usa para validar lo que devuelve el LLM (y reintentar si no cumple).
- evals/runner.py lo usa para leer la categoría predicha sin adivinar con regex.
- Quien consuma el servicio (el agente de soporte, otro sistema) confía en que la
  salida SIEMPRE tiene esta forma. Por eso es un "contrato": no cambia.
"""
# BaseModel es la clase base de Pydantic. Una clase que hereda de ella convierte sus
# anotaciones de tipo (answer: str, etc.) en reglas que se VERIFICAN al crear un objeto.
# En Python normal, `x: int` es solo una sugerencia que nadie comprueba; con BaseModel,
# si los datos no cumplen, Pydantic lanza ValidationError.
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Categorías válidas: ÚNICA FUENTE DE VERDAD
# ---------------------------------------------------------------------------
# Las escribimos una sola vez, acá. El modelo, el prompt y el runner de evals las
# importan de este lugar. Si mañana se agrega "sales", se cambia en una sola línea y
# todo el sistema se entera; nada queda desincronizado.
#
# ¿Por qué una tupla y no una lista? Porque una tupla es inmutable: ningún módulo puede
# hacer CATEGORIES.append("x") por accidente y cambiar el contrato en tiempo de ejecución.
CATEGORIES = ("billing", "technical", "account", "other")

# Literal[...] es un tipo que solo acepta ESOS valores exactos: "billing" pasa y
# "Billing" o "facturacion" no.
#
# El truco: Literal[CATEGORIES] (pasando la tupla) equivale a escribir
# Literal["billing", "technical", "account", "other"]. Así el tipo se DERIVA de la
# tupla, y no tipeamos los strings dos veces.
#
# Alternativas descartadas:
# - Enum: también sirve, pero para 4 strings es más código y obliga a convertir
#   Category.BILLING -> "billing" al serializar.
# - Un @field_validator que normalice (por ejemplo, "Billing".lower()): sería más
#   permisivo, pero ESCONDERÍA que el prompt no se está respetando. Preferimos que falle,
#   que el retry le avise al modelo y que los evals lo midan.
Category = Literal[CATEGORIES]


class TriageResponse(BaseModel):
    """Respuesta estructurada para un ticket de soporte."""

    # strict=True: sin conversiones silenciosas de tipo. En el modo por defecto (laxo),
    # Pydantic acepta "confidence": true como 1.0 y "0.9" (un texto) como 0.9. El contrato
    # pasaría aunque el modelo no lo respete, que es justo lo que queremos detectar (fila 1
    # del repaso). El entero 1 sigue pasando: en JSON, 1 y 1.0 son el mismo número.
    model_config = ConfigDict(strict=True)

    # Texto de respuesta propuesto para enviarle al cliente.
    # Field(...) agrega reglas de DOMINIO encima del tipo. min_length=1 rechaza "":
    # un string vacío es un str válido, pero no es una respuesta.
    answer: str = Field(min_length=1)

    # Qué tan seguro está el modelo de su clasificación, de 0 (nada) a 1 (total).
    # ge = "greater or equal" (>=) y le = "less or equal" (<=). Usamos ge/le y no gt/lt
    # porque 0.0 y 1.0 son valores legítimos.
    # Esto rechaza 92: algunos modelos devuelven porcentajes en vez de proporciones, y
    # aceptar 92 rompería cualquier umbral del tipo "si confidence < 0.6, escalar".
    #
    # Ojo: esta confianza la REPORTA el propio modelo y no está calibrada (un 0.9 no
    # significa que acierte el 90% de las veces). Los evals pueden medir cuánto vale.
    confidence: float = Field(ge=0, le=1)

    # A qué tipo de consulta pertenece el ticket. Solo uno de los 4 valores de CATEGORIES.
    category: Category

    # Acciones sugeridas para el agente humano (por ejemplo, "emitir reintegro").
    #
    # Hay dos niveles de reglas distintos:
    # - Sobre la LISTA: no ponemos min_length, así que [] es válida. Decisión de diseño:
    #   hay tickets (una consulta comercial "other") donde el agente solo tiene que
    #   enviar la respuesta y no hay nada más que hacer.
    # - Sobre CADA ELEMENTO: ningún string puede estar vacío. Para eso, la regla va
    #   dentro del tipo del elemento. Annotated[str, Field(min_length=1)] significa
    #   "un str que además cumple min_length=1", y list[...] aplica eso a cada ítem.
    #   Si escribiéramos `actions: list[str] = Field(min_length=1)`, la regla se
    #   aplicaría a la lista (al menos 1 elemento), que es otra cosa.
    actions: list[Annotated[str, Field(min_length=1)]]
