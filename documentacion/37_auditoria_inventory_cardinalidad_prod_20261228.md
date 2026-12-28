# Auditoría de cardinalidad Inventory para PDD PROD — 28/12/2026

## Alcance y método

Consulta de solo lectura en `connexa_platform_ms`. Se tomó la última versión
aprobada del scope operativo del CD 41: ID 70, UUID
`e5ecb3e0-33d8-419a-a709-285315010ded`, fecha de negocio 25/12/2026,
36.240 pares. La corrida PDVB del 27/12/2026 usó esta versión. Se reprodujeron
las cinco uniones de `_read_inventory_parameters` de `daily_decas.py`; el
control falla cuando esas uniones devuelven más de una fila por par.

## Resultado con la lectura anterior al cambio

| Artículo | Sucursal | Filas que recibe PDD | Vínculos producto/sucursal | Reposiciones activas | Filas de la vista de parámetros |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 10618 | 37 | 6 | 3 | 2 | 2 |
| 10618 | 48 | 6 | 3 | 2 | 2 |
| 31472 | 48 | 6 | 3 | 2 | 2 |

En los tres casos, los vínculos `inv_product_site` están inactivos. Dos de los
tres tienen reposiciones `active=true` con `target_stock_days` distintos (0 y
60); el tercer vínculo no tiene reposición. La lectura de PDD une también
vínculos y reposiciones inactivos, por lo que desactivar una reposición por sí
solo no garantiza una única fila en la lectura anterior.

## Corrección del lector PDD y verificación de solo lectura

`_read_inventory_parameters` ahora une únicamente `inv_product_site.active=true`
y `inv_product_site_replenishment.active=true`. También relaciona la vista
`inv_planning_parameters_v` con el mismo `product_site_id` y
`replenishment_id`, de modo que una política de un vínculo inactivo no reaparezca
por esa unión. Los `LEFT JOIN` conservan una fila de diagnóstico para pares sin
política activa, que el mecanismo existente de cobertura puede excluir.

La consulta equivalente ejecutada en PROD sobre el mismo scope devolvió:

| Resultado | Pares |
| --- | ---: |
| Parámetro activo utilizable | 36.237 |
| Ambigüedad con el filtro nuevo | 0 |
| Sin `product_site` activo | 3 |

Los tres pares excluidos son 10618/37, 10618/48 y 31472/48. La segunda
consulta del SQL de auditoría los muestra con
`ACTIVE_PRODUCT_SITE_MISSING`; el diario registra `PRODUCT_SITE_MISSING` para
la misma ausencia. La función real se verificó con esos tres pares más uno
válido: leyó cuatro filas, conservó una y excluyó tres. El límite del diario
debe permitir al menos tres exclusiones (`PDD_INVENTORY_MAX_EXCLUDED_PAIRS`,
valor predeterminado 1000)
para que continúe. Esos pares no generarán necesidades automáticas mientras
no tengan un vínculo activo válido. **El cambio de código requiere despliegue;
la lectura ejecutada actualmente en PROD conserva el comportamiento anterior.**

No se hallaron, dentro de los 36.240 pares, códigos de producto o sucursal
duplicados ni ausencia de una fila de política en la vista.

## Riesgo fuera del scope

En todo Inventory hay 70 pares con múltiples vínculos o reposiciones históricas:
3 son los anteriores y 67 están fuera del último scope aprobado. Distribución por
artículo: 10618 (2 pares), 1120 (32), 31472 (1), 45639 (1), 87259 (34).
No hay ningún par con más de un vínculo activo ni con más de una reposición
activa sobre vínculos activos en todo Inventory. Los 67 restantes no causan
ambigüedad con el lector corregido en su estado actual; volverían a ser un
riesgo si se activaran registros duplicados. No se encontraron códigos `inv_product.ext_code` ni
`inv_site.code` duplicados.

## Otro hallazgo

Las 37 versiones operativas de scope tienen `is_current=false`. El publicador
inserta versiones con ese valor y las corridas recientes seleccionan el scope
por UUID explícito; este dato no explica el error de cardinalidad observado.
Conviene definir el contrato de `is_current` antes de usarlo para consultas o
preflights operativos. Esta auditoría se ancló en la última versión aprobada.

## Acción operativa

1. Desplegar la corrección del lector PDD. Revisar los tres pares sin vínculo
   activo con el dueño de Inventory si deben volver a planificarse; conservar
   la política de días que corresponda al negocio.
2. Repetir las dos primeras consultas de
   `backend/contracts/sql/pdd_inventory_cardinality_audit_prod_readonly.sql`
   antes de DAILY_DECAS. Se esperan cero ambigüedades y tres exclusiones,
   mientras Inventory no cambie.
3. Incorporar este control como preflight del diario y revisar una restricción
   de unicidad de `(product_id, site_id)` y de `(product_site_id)` una vez
   depurados los duplicados, según el contrato de Inventory.

Archivos de evidencia:
`pdd_inventory_scope_ambiguities_20261228.csv` (3 filas) y
`pdd_inventory_global_duplicates_20261228.csv` (70 filas).
