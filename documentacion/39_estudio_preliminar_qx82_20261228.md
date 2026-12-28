# Estudio preliminar de deuda logística QX/CD82 — 2026-12-28

## Decisión de alcance

El universo QX solicitado es **`cod_cd = '82CD'` y `abastecimiento = 3`**, definido por par sucursal–artículo. Se exige además **`active_for_purchase = 1` en la ficha del artículo del origen 82**, igual que en el scope de CD41. No se incluye `abastecimiento = 0` aunque también tenga ruta `82CD`. La semántica del modo 3 está documentada en [ADR-001](../PDD%20-%20ADR-001%20Universo%20Distribuible%20CD41.md).

Este documento registra una auditoría de solo lectura sobre la fuente PROD `diarco_data` el 28/12/2026. No se creó un scope, estimación ni backlog QX en producción.

## Tamaño y disponibilidad de fuentes

| Control | Resultado |
| --- | ---: |
| Filas/pares fuente `82CD`, modo 3 | 226.383 |
| Sucursales/artículos fuente | 84 / 10.208 |
| Pares comercialmente activos (`habilitado`, `active_for_sale`, `active_on_mix` = 1) | 62.692 |
| Pares luego de exclusiones actuales de sucursales y categorías PDD, antes del filtro de compra del origen | 58.793 |
| Sucursales/artículos antes del filtro de compra del origen | 76 / 2.955 |
| **Pares candidatos finales con `active_for_purchase = 1` en origen 82** | **47.801** |
| **Sucursales/artículos candidatos finales** | **66 / 1.839** |
| Pares descartados porque el artículo en 82 tiene `active_for_purchase <> 1` | 10.992 |
| Pares sin fila de artículo en 82 | 0 |

La foto de `src.base_productos_vigentes` llega al **28/12/2026 06:58:54 ART**. Las exclusiones aplicadas en esta medición son `src.sucursales_excluidas` y rubro 13/subrubros 3818 y 3838, iguales a la política actual de PDD. Se excluye el origen 82 como destino.

Para los **58.793** pares previos al filtro de compra hay fila de stock de sucursal y de origen 82 en `src.base_stock_sucursal` con `fecha_stock = 27/12/2026`; por lo tanto los **47.801** pares seleccionados también están cubiertos por filas. Los **2.955** artículos previos al filtro tienen registro histórico de stock de diciembre en `src.t710_estadis_stock` para 82, incluidos los **1.839** seleccionados. Esto acredita presencia de registros; todavía hay que verificar valores, continuidad diaria, cierres y calidad. En `src.mv_base_oc_pendientes` hay **5.290** filas con destino 82, sin haber comprobado aún su correspondencia con el scope QX.

En `src.base_ventas_extendida`, **33.832** pares del universo previo al filtro de compra, de **66** sucursales, tienen ventas en los siete días del 21 al 27/12. Falta repetir esa medición para los **47.801** pares definitivos. La fuente cruda llega al 27/12 y la enriquecida al 26/12. Un par sin ventas en siete días no implica un faltante de datos: requiere evaluar el panel completo y su historia. Tampoco se infiere todavía calidad predictiva.

Como control de exclusión, `82CD` con `abastecimiento = 0` tiene **138.807** pares fuente en **50** sucursales; queda fuera del alcance acordado.

## Regla de compra del origen

Se adopta para QX la misma regla del scope de CD41: **el artículo debe tener `active_for_purchase = 1` en el origen 82**. La regla reduce el universo de **58.793 a 47.801 pares** y de **76 a 66 sucursales**; los **10.992** pares restantes quedan fuera del candidato QX.

También falta auditar para los pares elegidos la cobertura de parámetros vigentes en Inventory (`product_site.active = true` y `replenishment.active = true`), los días objetivo y el tiempo de preparación del circuito QX. La presencia de stock y ventas no sustituye esa verificación.

## Impacto en PDD

El código actual está fijado a CD41: [config.py](../backend/pdd_backend/config.py) rechaza otro `PDD_ORIGIN_CD`; [prepare_scope_snapshot.sql](../backend/pdd_backend/sql/scope/prepare_scope_snapshot.sql) selecciona `41CD`/modo 0; el DDL analítico y el operativo contienen restricciones de origen 41 y, para los pares, ruta `41CD`/modo 0. El flujo de estimación y el cálculo diario ya parametrizan varias lecturas de stock/ventas por origen y scope, pero necesitan un contrato de scope 82, validación de parámetros, modelo/configuración propios y pruebas de convivencia por origen. Cambiar solo la variable de entorno no puede habilitar QX.

Plan de trabajo propuesto:

1. Auditar el cruce de los 47.801 pares con Inventory activo, stock cuantitativo, ventas históricas, pedidos en tránsito y cobertura temporal.
2. Construir un scope QX versionado y una ejecución analítica aislada, con validación de restricciones y claves por origen.
3. Calibrar y hacer backtest del modelo QX; revisar días objetivo, lead time y política de faltantes para este circuito.
4. Integrar el resultado al cálculo diario solo después de contrastar estimaciones y preservar la operación de CD41.

## Consulta base reproducible

```sql
SELECT p.c_sucu_empr AS sucursal, p.c_articulo AS articulo
FROM src.base_productos_vigentes AS p
WHERE p.cod_cd = '82CD'
  AND p.abastecimiento = 3
  AND p.habilitado = 1
  AND p.active_for_sale = 1
  AND p.active_on_mix = 1
  AND p.c_sucu_empr <> 82
  AND EXISTS (
      SELECT 1 FROM src.base_productos_vigentes AS origen
      WHERE origen.c_sucu_empr = 82
        AND origen.c_articulo = p.c_articulo
        AND origen.active_for_purchase = 1
  )
  AND NOT EXISTS (
      SELECT 1 FROM src.sucursales_excluidas AS e
      WHERE e.c_sucu_empr = p.c_sucu_empr
  )
  AND NOT EXISTS (
      SELECT 1 FROM src.m_3_articulos AS a
      WHERE a.c_articulo::integer = p.c_articulo::integer
        AND a.c_rubro::integer = 13
        AND a.c_subrubro_1::integer IN (3818, 3838)
  );
```

Resultado al corte auditado: **47.801 pares únicos**.
