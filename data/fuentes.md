# Fuentes de datos del chatbot

Inventario según la sección 7.3 del Hito 2: documento, dependencia responsable, temas, versión o fecha, enlace y fecha de consulta.

## Plan de estudio

| Campo | Valor |
|---|---|
| Documento | Plan de estudio de la Licenciatura en Ingeniería de Sistemas y Computación (LISC), vigente desde el I semestre 2025 (código FUTP-SG-JRHA-04-1) |
| Responsable | Secretaría General, UTP |
| Temas | Asignaturas, semestre, créditos, requisitos |
| Archivos | `data/csv/asignaturas.csv` (59 asignaturas, 221 créditos), `data/csv/alias.csv` |

Interpretaciones pendientes de confirmar con la Secretaría:
- Un requisito "S" se tomó como posible correquisito.
- Una celda con varios códigos se tomó como "todos son obligatorios" (regla R2).
- No hay datos de versiones anteriores del plan, así que el bot solo responde para el plan vigente.

## Pagos y trámites (`data/csv/tramites.csv`)

Fecha de consulta: 2026-12-13. Responsable: UTP (Finanzas y Secretaría General). Todas las páginas están en utp.ac.pa.

| Página | Última actualización publicada | Código |
|---|---|---|
| Pago de matrícula completa | 2026-04-09 | MAT-COMPLETA |
| Pago de matrícula de postgrado y maestría | 2026-04-09 | MAT-POSGRADO |
| Pago parcial y saldo pendiente de matrícula | 2026-06-15 | MAT-PARCIAL |
| Pago de servicios de Secretaría General | 2025-09-23 | SEC-GENERAL y HISTORIAL |
| Pago de otros servicios y saldos pendientes | 2022-04-04 | OTROS-SERV |
| Procedimientos de solicitud y pago | 2022-04-05 | General |

Las URL exactas están en la columna `fuente` de `tramites.csv`.

Lo que NO publican esas páginas, y por eso el bot responde "no tengo esa información": montos, fechas límite y horarios. Las páginas hacen referencia a un PDF de costos de 2017 que no se leyó por ser antiguo.

## Cuándo revisar

Las páginas de pagos cambian cada semestre. Antes de una evaluación o demo, volver a consultarlas y actualizar `actualizado` y `consultado` en `tramites.csv`; luego `python -m scripts.validar_datos` y `python -m scripts.load_graph`.
