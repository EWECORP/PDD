# Diagnostico de cobertura Inventory, 29/11/2026

## Evidencia de Prefect

El precheck TEST de las 17:00 ART del 28/11 (`auburn-teal`) termino `Failed`:
38.552 pares en el scope activo, 155 incompletos, limite 100 y cero necesidades
dirigidas afectadas. Motivos: 43 `REPLENISHMENT_MISSING` y 112
`REPLENISHMENT_INACTIVE`. El precheck PROD de la misma hora completo con
`WARNING_CONTINUE`: 43 faltantes y ninguna politica inactiva. Los 43 son del
articulo 526.

La sincronizacion y el mantenimiento nocturno activaron despues el scope
`ab331a74-fee0-48bd-ba83-5d50418e70c4`, con 38.629 pares. Los masters de
PROD (21:00 ART) y TEST (23:35 ART) del 28/11 fallaron al volver a verificar
Inventory. PROD: 115 incompletos, todos `REPLENISHMENT_MISSING`. TEST: 260
incompletos: 72 `PRODUCT_MISSING`, 43 `REPLENISHMENT_MISSING` y 145
`REPLENISHMENT_INACTIVE`. El precheck de las 17:00 no refleja necesariamente
el scope posterior a la sincronizacion de fuentes. La programacion efectiva
consultada el 29/11 es PROD 21:00 y TEST 23:35 ART.

Se repitio la lectura del scope nocturno con la funcion de cobertura PDD,
solo `SELECT`, y se exportaron las listas completas:

- `data/auditorias_inventory_20261129/pares_incompletos_TEST_scope_20261128.csv`
- `data/auditorias_inventory_20261129/pares_incompletos_PROD_scope_20261128.csv`

Las 115 ausencias de PROD se concentran en los articulos 526 (43 pares),
33989 (36) y 33990 (36). En TEST, los dos ultimos articulos ni siquiera
existen en `inventory.inv_product`; en PROD existen, pero les falta la politica
de reposicion para los pares del scope. Las 145 politicas inactivas de TEST
corresponden a 14 articulos; los mayores grupos son 17429 y 24828 (31 cada
uno), 73637 (18), 74713 (16) y 72477 (14).

## Extraccion SGM y limite del cargador

El proceso historico es `cargas_inventory/load_environment.py`, descrito en
`cargas_inventory/README.md`. Extrae una foto de `diarco_data`, resuelve
codigos de producto/sucursal en Inventory, hace preview, apply y verify.
Inserta politicas ausentes activas; conserva las existentes y **no reactiva**
las inactivas. Su fuente es `src.base_productos_vigentes`, el cierre de
`src.base_stock_sucursal`, `src.t050_articulos` y
`src.t055_lead_time_b2_sucursales`.

La extraccion completa actual se detuvo antes de crear CSV porque hay 3.166
filas de `src.base_productos_vigentes` con `abastecimiento=136`, fuera de los
codigos 0-3 aceptados. No se aplico ningun cambio a Inventory. El directorio
vacio de la captura fallida se retiro.

Se hizo una extraccion acotada y de solo lectura para los 115 pares ausentes:
`data/auditorias_inventory_20261129/candidatos_reposicion_SGM_scope_20261128.csv`.
Todos los pares estan presentes en la fuente y en el cierre de stock del
28/11; los 115 tienen `abastecimiento=0` (entrega desde CD),
`q_dias_stock=0` y `q_dias_sobre_stock=0`. En 87 falta `dias_preparacion`; el
cargador historico lo reemplazaria por 0. Esos valores son una propuesta
inferida, **no una politica aprobada ni cargada**. Confirmar si dias objetivo
cero expresa que estos articulos no deben generar deuda, antes de activar
politicas para ellos.

## Orden de resolucion

1. Confirmar con responsables de SGM/Inventory el significado de
   `abastecimiento=136`, dias objetivo cero y preparacion faltante. Corregir
   la fuente o versionar el mapeo antes de repetir el bootstrap completo.
2. Sincronizar en TEST los productos 33989 y 33990 y sus relaciones
   articulo-sucursal mediante el proceso de maestros autorizado. El writer V2
   documentado en `CNX_DIARCO_SYNC_V2` es manual y los legacy estan pausados;
   verificar plan, permisos y limites de ese corte antes de escribir.
3. Revisar y dar de alta las politicas ausentes con los valores aprobados,
   captura/preview y auditoria. El bootstrap completo actual no es aplicable
   mientras persista el codigo 136. No insertar UUID ni defaults a mano.
4. Investigar las 145 politicas inactivas de TEST. Son filas existentes, no
   ausencia de extraccion. La auditoria de una muestra del articulo 17429
   muestra que fue insertada con `active=false` el 17/09 y mantuvo ese estado
   en actualizaciones posteriores; `updated_by` solo identifica el ultimo
   escritor. Reactivar solo los pares cuyo estado haya sido validado por
   negocio/Inventory. No copiar el estado de `inv_product_site`.
5. Repetir precheck sobre la foto posterior a la sincronizacion y luego los
   masters pendientes, comprobando DAILY_DECAS y backlog por ambiente. Un
   segundo precheck despues del READY de fuentes daria alerta util antes del
   master nocturno.
