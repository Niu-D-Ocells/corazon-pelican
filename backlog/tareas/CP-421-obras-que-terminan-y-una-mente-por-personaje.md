---
id: CP-421
titulo: Obras que terminan y una mente por personaje
estado: en-curso
fecha: 2026-12-26
prioridad: P1
hito: F4
depende_de: [CP-415, CP-218]
tipo: code-heavy
complejidad: media
duracion_min: 240
sensibilidad: public
reglas: [R-07, R-10, R-15]
---

## Objetivo

Que Leah y Elliott puedan acabar una obra, y que cada pulso lo piense una sola mente.

## Diagnóstico (servidor, 0.3.2, del 11 al 26 de diciembre)

Detalle en [`docs/verifications/2026-12-26-runtime-0.3.2-obras-y-mentes.md`](../../docs/verifications/2026-12-26-runtime-0.3.2-obras-y-mentes.md).

- 14 obras abiertas, 12 abandonadas, 0 terminadas. En los 12 abandonos, `abandonar` era el único paso ofrecido.
- `CORAZON_PERSONAJE` no filtraba: los dos servicios procesaron 259 de los 260 pulsos. La idempotencia del motor lo ocultaba.
- `instruccion_visual_vacia` causó 49 rechazos de motor en los pulsos de Leah que ofrecían `trabajar`.
- Un campo prescindible mal formado (`obra`, `semillas`, `agenda`) descartaba la respuesta entera.
- De noche, la escena decía «The day keeps you company under an open sky».

## Cambio (0.3.3)

- **Motor:** `AccionesPermitidas` no ofrece `abandonar` a solas y `ValidarPropuesta` lo rechaza el día de la sesión y en reposo. `obra_en_taller.decision`. Variantes `soleado_noche` y `despejado_noche`. Las plantillas inglesas usan «at {lugar}».
- **Esquema:** `pulso.schema.json` admite `obra_en_taller.decision` y la opción de talla `archivar`, que el motor ya enviaba.
- **Mente:** filtro por personaje; `mente/reparacion.py`; el esquema del pulso exige `instruccion_visual` al trabajar un cuadro; los rótulos del plan («## Intro») se quitan del texto; el sprite se sube también si el cierre se acepta en una reformulación; el prompt deja de repetir la obra y el cuaderno en los hechos; si el motor rechaza solo un campo prescindible, la mente lo quita y reenvía sin otra llamada al modelo.
- **Plantillas:** desaparece «en pleno {estacion}», que daba «en pleno primavera».

## Criterios de aceptación

- [x] `Abandonar_nunca_es_el_unico_paso_y_no_se_acepta_tras_la_sesion_ni_en_reposo`, `De_noche_el_cielo_despejado_no_habla_del_dia` y `mente/tests/test_reparacion.py`.
- [x] El esquema y el prompt nuevos se construyen sin error con 16 pulsos reales de producción.
- [x] Ensayo en SMAPI con partida DEV aislada y modelo de reglas: [`docs/verifications/2026-12-26-ensayo-0.3.3-smapi.md`](../../docs/verifications/2026-12-26-ensayo-0.3.3-smapi.md).
- [ ] Desplegado (motor y mente a la vez, ADR-0005): ningún pulso procesado por las dos mentes.
- [ ] Una semana en el servidor: al menos una obra terminada por personaje y ningún abandono sin otro paso ofrecido.
- [ ] Con 0.3.3, medir la proporción de pulsos con respuesta aplicada. Con 0.3.2 fue 174 de 260, contando con dos intentos independientes por pulso.
