# Changelog de los prompts

Cada versión es un archivo nuevo en `prompts/`, y ninguna se edita después de medirla (M1L2 →
Plantillas y versionado de prompts): `tests/check_prompts.py` falla si el texto de una versión ya no
es el de sus corridas. Cada entrada dice qué cambió, por qué y qué se espera medir. El resultado se
agrega cuando se corre el holdout. Las corridas están en `evals/results/`.

## v1 (2026-12-03)

- **Qué tiene:** el rol (soporte de nivel 1 de Nubbix), la tarea, una definición por categoría, dos
  reglas de seguridad y la línea de formato JSON. Es zero-shot: no trae ejemplos.
- **Por qué:** es la versión base de las fases 0 a 5.
- **Resultado (fase 5, holdout de 32 casos):**
  - Claude Haiku 5.5: 31/32 y 32/32;
  - Nemotron: 31/32.

  Los únicos errores son EV-018 (Claude, en una de sus dos corridas) y EV-019 (Nemotron). Los dos
  son de la regla "si algo del sistema falla, es technical", que v1 no tiene.

## v0 (2026-12-07)

- **Qué tiene:** es v1 sin el contexto de negocio.
  - Saca la descripción de Nubbix, las definiciones de las categorías y las reglas.
  - Conserva el rol, la tarea, los nombres de las categorías, la línea de formato JSON y la plantilla user.
- **Por qué:**
  - v1 quedó en el techo, y no había contra qué medir cuánto aporta ese contexto.
  - Tiene la forma de la v1 de la clase (M1L2).
  - Se agregó después de v1, como línea base de medición. No es candidata a producción: no trae las reglas de seguridad.
- **Qué se espera medir:** que acierte menos que v1 en los casos ambiguos, porque no conoce los
  bordes de Nubbix. Para que la diferencia sea significativa, McNemar con Bonferroni pide 7 casos que
  v1 acierta y v0 no, sin ninguno al revés.
- **Resultado:** pendiente de medir (tarea 4 de la fase 6).
