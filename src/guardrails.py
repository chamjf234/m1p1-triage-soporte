"""Guardrails de seguridad (M1L4). Pensá en capas.

Entrada (antes de llamar al LLM), al menos uno:
- Detección de injection o jailbreak (heurística, moderación, o ambas).
- Decidí qué hace el sistema si detecta algo: ¿rechaza?, ¿responde category=other
  y una acción de escalar a un humano?

Salida (después de validar con Pydantic), al menos uno:
- Validación de contenido: ¿la respuesta filtra el system prompt?, ¿promete
  reembolsos o acciones que el bot no puede hacer?

Pregunta clave: ¿por qué el ticket del usuario va en un mensaje separado del
system prompt y no concatenado en el mismo string?
"""
