# Extensiones posteriores al Beta

Este documento resume qué se agregó, a qué parte del Hito 2 corresponde y cómo comprobarlo. No sustituye a `Hito3_informe.md`, que no se tocó.

## Qué se agregó

| Función | Dónde | Hito 2 |
|---|---|---|
| Memoria de trabajo: el estudiante declara materias aprobadas ("ya aprobé Cálculo I") y puede olvidarlas | `engine.py`, `dialogo.py`, panel en la interfaz | Memoria de trabajo, R6 |
| Preguntas pendientes del bot: elegir entre opciones, confirmar una materia parecida, pedir la materia que falta | `dialogo.py` | Gestor de diálogo, R5 |
| R5 distingue "la materia no existe" de "falta la materia" | `engine.py` | R5 (el informe ya lo afirmaba; el código del Beta no lo hacía) |
| Cadena completa de prerrequisitos y de dependientes | plantillas `prerrequisitos_cadena` y `dependientes_cadena` | CQ3, CQ4 |
| Pagos y trámites (intención `tramites`) con solo las seis páginas de utp.ac.pa | `tramites.csv`, nodos `Tramite` | Ampliación acordada |
| Corrección de letras transpuestas ("smeestre") y saludos al inicio | `nlp.py` | NLP |
| Validación de CSV antes de cargar; si hay errores el grafo no se borra | `validacion.py`, `load_graph.py` | Carga de datos (P4) |
| Sesiones con caducidad (2 h, máximo 500) y endpoints de salud y sesión | `main.py` | API |
| Análisis extra: umbral, modelos, robustez, línea base, matriz de confusión, kappa | `evaluar_extra.py` | Sección 10 |

Quedan fuera (`fuera_alcance`): retiro, inclusión, becas y graduación (CQ6 a CQ9).

## Cómo probarlo

1. `pytest` corre sin Docker con un grafo simulado. Con Neo4j encendido usa el real; `GRAFO_SIMULADO=1` fuerza el simulado.
2. `python -m scripts.load_graph` y luego `pytest`: incluye `test_paridad_neo4j.py`, que compara el grafo real con el simulado.
3. `python -m scripts.evaluate dev <etiqueta>` y `python -m scripts.evaluate test <etiqueta>`.

## Advertencias

- Las cifras obtenidas con el grafo simulado son indicativas. Con el simulado: test (71 preguntas) éxito de extremo a extremo 0.887, macro-F1 0.936, 0 respuestas incorrectas; dev (42) 0.881. Hay que repetirlas con Neo4j antes de citarlas.
- Las nuevas consultas Cypher (cadenas y `Tramite`) no se han ejecutado contra Neo4j real.
- El conjunto de test cambió (71 preguntas, dos reetiquetadas hacia pagos), así que no es comparable con el informe.
- Varias mejoras se motivaron por errores vistos en test, por lo que ese conjunto ya no es un holdout limpio. Conviene armar preguntas nuevas, escritas sin mirar el sistema.
- Calibración: la probabilidad del clasificador es conservadora (ECE cercano a 0.2); el umbral 0.45 se mantuvo porque 0.35 a 0.45 dan lo mismo en dev.
- Con una falta de tecleo en la pregunta el éxito baja a 0.80 (1 respuesta incorrecta); es la debilidad más visible.
- Sin montos ni fechas de pago: no están publicados.
