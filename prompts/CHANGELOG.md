# Changelog de los prompts

Cada versión es un archivo nuevo en `prompts/`, y ninguna se edita después de medirla (M1L2 →
Plantillas y versionado de prompts): `tests/check_prompts.py` falla si el texto de una versión ya no
es el de sus corridas. Cada entrada dice qué cambió, por qué y qué se espera medir. El resultado se
agrega cuando se mide la versión. Las corridas están en `evals/results/`.

## v3 (2026-12-07)

- **Qué cambió respecto de v2:** un octavo ejemplo, EV-024 (dev). El cliente pide configurar un permiso, pregunta "¿se puede?" y de paso pregunta el precio. Su categoría es account. Va justo antes de EV-036, que trae el mismo "¿se puede…?" con la etiqueta contraria. Todo lo demás es v2 textual: `tests/check_prompts.py` revisa que v3 sea v2 más ese ejemplo y nada más. Lo que dice la explicación del ejemplo se revisa a mano.
- **Por qué:**
  - En la corrida de dev, v2 con Claude clasificó EV-024 como other, con confidence 0,6. Su respuesta hablaba de configurar permisos, pero sus acciones preguntaban si la función estaba en el plan. Eso sugiere que leyó el "¿se puede?" como el pedido de una función que el sistema no tiene, o de otro plan (reglas 3 y 8). v2 también trae EV-036 como ejemplo, con el mismo "¿Se puede…?" y la etiqueta other: puede haber pesado.
  - v1 lo había acertado con los dos modelos.
  - Es el método de M1L2 → Few-shot: un caso real donde el modelo se equivocó, corregido, como ejemplo. EV-024 es de dev, no del holdout.
- **Qué se espera medir:**
  - en dev, que los 6 casos que no son ejemplos sigan bien (v2 los acertó todos), en especial EV-034 ("¿Tienen una API pública…?", other), el más cerca del ejemplo nuevo. EV-024 ahora es ejemplo: acertarlo solo confirma que se lee;
  - en el holdout, lo mismo que se esperaba de v2. v3 reemplaza a v2 en las corridas del holdout y en la decisión D6.
- **Resultado (2026-12-07):** en dev, 14/14 con Claude y con NVIDIA. En el holdout, Claude dio 32/32 y 32/32, sin ruido, y Nemotron 30/32 (rompe EV-008, que v1 acertaba). Contra v1, en las primeras corridas de Claude: 1 caso arreglado (EV-018) y ninguno roto, p = 1,0. Contra v0: 2 arreglados y ninguno roto, p = 0,5. Cuesta USD 0,000369 por acierto (1,45 veces v1); como acertó todo, es también su costo por llamada, por debajo de los USD 0,00040 que se estimaron: la entrada fue más o menos la esperada (2.514 tokens), pero la salida bajó de 309 a 234 tokens. Su p50, promediando sus dos corridas, es de 1,9 s, contra 2,9 s. Cumplió la regla fijada antes de correr, así que pasa a ser el prompt por defecto.

## v2 (2026-12-07)

- **Qué cambió respecto de v1:**
  - la política de etiquetado entera, en 11 reglas para los casos dudosos;
  - siete ejemplos de dev, textuales, cada uno con la regla o la definición que lo resuelve:
    - dos pares de contraste, con el mismo tema con y sin una falla del sistema: EV-002 y EV-045, y EV-023 y EV-046;
    - un par de la regla 3, algo que dejó de andar contra una función que no existe: EV-013 y EV-036;
    - un caso multi-tema: EV-025;
  - cada campo de la respuesta, descrito en prosa, sin la línea de sintaxis JSON. La prosa dice que `actions` puede ir vacía, como permite el contrato.

  Las dos reglas de seguridad de v1 quedan textuales.
- **Por qué:**
  - Los dos errores de v1 en el holdout (EV-018 y EV-019) son de la regla 1, que v1 no tiene.
  - Va la política entera, y no solo esa regla, porque se escribió antes de medir: no depende de qué casos fallaron.
  - Los ejemplos salen de dev (fila 7 del repaso) y muestran la ambigüedad real (M1L2 → Few-shot). En dev, v1 falló EV-036 y EV-046 con los dos modelos, y EV-013 con NVIDIA: los tres son ejemplos.
  - La regla 2 dice en qué orden se aplica la política: primero se elige el tema que manda, y después ese tema se clasifica con las demás reglas. Si nada bloquea ni urge, manda lo que pide hacer o reclama, como en EV-024 (dev: pide un permiso y de paso pregunta el precio). La regla 1 aclara que un cobro de más o repetido no es una falla. Las aclaraciones salieron de la revisión, antes de medir: sin ellas, la regla 1 podía imponerse a la 2 en EV-003 (dev, un débito repetido que la política etiqueta billing), y un cobro de más como el de EV-001 (dev) podía leerse como una falla.
  - Con structured output, la línea de sintaxis sobra. Además, NVIDIA no ve el schema: el prompt es lo único que le dice qué va en cada campo (fila 10 del repaso).
- **Qué se espera medir:**
  - que no rompa casos que v1 acierta;
  - que resuelva los ambiguos de la regla 1 en las dos corridas;
  - cuánto más cuesta por los ~1.480 tokens de entrada extra. Estimado con 2,35 caracteres por token, medidos en las corridas de v1: USD 0,00040 por llamada, contra 0,00025 de v1.
- **Resultado:** en dev (2026-12-07), Claude dio 13/14 y NVIDIA 14/14. Claude falló EV-024, que v1 había acertado, así que v2 no se corre en el holdout: la reemplaza v3, que suma ese caso como ejemplo.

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
- **Resultado (2026-12-07, holdout):** Claude dio 30/32 y 30/32, sin ruido: falla EV-019 y EV-040 en las dos corridas. Nemotron dio 29/32. Contra v1, en las primeras corridas de Claude: 2 casos que v1 acierta y v0 no (EV-019 y EV-040) y 1 al revés (EV-018), p = 1,0, así que no es significativo. Cuesta USD 0,000245 por acierto. La v0 mínima acierta casi lo mismo que v1: con este holdout, el contexto de negocio no se distingue por exactitud.
