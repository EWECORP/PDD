# Backend analítico PDD

Primera implementación de las entidades pesadas alojadas en
`diarco_data.datamart`:

- `dm_pdd_scope_version`;
- `dm_pdd_scope_article`;
- `dm_pdd_scope_pair`;
- `dm_pdd_stock_diario`;
- `dm_pdd_venta_diaria`;
- `dm_pdd_pdvb_estimate_detail`;
- `dm_pdd_pdvb_backtest_detail`.

## Decisión de ejecución

El backend comparte Python, dependencias, Prefect Server y worker con FORECAST,
pero es un paquete separado. Los flows llaman tareas Python nativas; no lanzan
scripts mediante `subprocess`.

Los cálculos masivos se ejecutan con SQL set-based en PostgreSQL. Python se
limita a configuración, transacciones, ventanas, particiones y orquestación.

## Configuración

Se buscan variables en este orden:

1. archivo indicado por `PDD_ENV_PATH`;
2. archivo indicado por `FORECAST_ENV_PATH`;
3. `../FORECAST/.env` en el workspace de desarrollo;
4. `/srv/FORECAST/forecast_core/.env` o `/srv/FORECAST/.env`.

Las variables `PG_*` deben apuntar a `diarco_data`. No se registran contraseñas
en logs.

La selección funcional vigente no se guarda en el archivo de secretos. El
`.env` identifica solamente el ambiente y el proceso estable:

```text
PDD_RUNTIME_ENVIRONMENT=TEST
PDD_RUNTIME_PROCESS_CODE=DAILY_MASTER
```

Scope, modelo, configuración operativa y revisión del pipeline se resuelven
desde la versión `ACTIVE` de `audit.pdd_runtime_binding`. Los antiguos
`PDD_SCOPE_VERSION_UUID` y `PDD_MODEL_VERSION_UUID` se aceptan temporalmente
como fallback de migración cuando todavía no existe un binding activo.

Antes de usar el registro se aplica, una sola vez sobre `diarco_data`,
`PDD - Migracion Registro Runtime v3.1.sql`.

El rol PostgreSQL utilizado por PDD necesita `SELECT`, `INSERT` y `UPDATE`
sobre `audit.pdd_runtime_binding`, además de `USAGE` sobre el esquema
`audit`. Si Infra aplica la migración con otro rol, debe otorgar esos permisos
al usuario de `PG_USER` sin concederle privilegios de DDL.

### Gobierno de versiones runtime

Consultar la selección vigente y su historia:

```bash
pdd-etl runtime-config show --environment TEST
pdd-etl runtime-config history --environment TEST
```

Un scope nuevo sigue el orden obligatorio `capturar -> backfill -> validar ->
activar`. La activación valida membresía sellada, features hasta `D-1`, modelo,
configuración y readiness operativo, y reemplaza el binding anterior en una
sola transacción:

```bash
pdd-etl runtime-config activate \
  --environment TEST \
  --scope-version-uuid UUID_SCOPE \
  --model-version-uuid UUID_MODELO \
  --configuration-version-uuid UUID_CONFIGURACION \
  --pipeline-revision DAILY_PIPELINE_V3 \
  --effective-business-date 2026-09-23 \
  --activated-by identificador_corporativo \
  --reason "Motivo auditable"
```

El rollback crea una revisión nueva que copia la selección histórica; no
reescribe ni reactiva filas anteriores:

```bash
pdd-etl runtime-config rollback \
  --environment TEST --revision 1 \
  --effective-business-date 2026-09-23 \
  --activated-by identificador_corporativo \
  --reason "Motivo del rollback"
```

Para la promoción inicial de PROD de 2026-09-23 se usa:

- scope `c533e7e7-3363-4dc3-8127-24f48fe33522`;
- modelo `a0a35b25-628d-43f1-b651-82c97207fc60`;
- configuración PROD `3e5bd515-8642-4eb7-8058-844c67beb408`;
- pipeline `DAILY_PIPELINE_V3`.

El scope se promueve de forma transaccional y auditable mediante
`PDD - Promocion Scope PROD 20260924.sql`. Los manifiestos aprobados incluyen
`approved_by`; al materializarlos por primera vez en la base operativa, PDD
registra además `approved_at`. Una versión `APPROVED` sin esos metadatos se
rechaza antes de publicar.

## Instalación en el entorno FORECAST

Desde el virtualenv usado por el worker:

```bash
cd /srv/PDD/backend
python -m pip install -e .
```

Esto reutiliza el entorno, no el código monolítico de FORECAST.

## Primera carga

Antes de calcular features se debe capturar una versión inmutable del scope.
El comando usa una transacción `REPEATABLE READ`, materializa artículos y pares
y guarda conteos y checksums en la misma confirmación:

La política de categorías no comerciales vive en
`pdd_backend/rules/scope_exclusions.json`. Actualmente excluye del PDVB el
rubro 13, subrubros de nivel 1 3818 y 3838 (`INSUMOS`). La captura valida los
códigos y nombres contra `src.m_1_categorias` y excluye los artículos asignados
en `src.m_3_articulos`. Para incorporar otra categoría se agrega una regla al
JSON y se emite una nueva versión de scope; nunca se modifica una versión ya
capturada.

La ruta se determina a nivel artículo–sucursal, sin inferirla por el número de
sucursal. El scope selecciona exclusivamente `cod_cd = '41CD'` y
`abastecimiento = 0`. Los modos 1 (proveedor), 2 (cross docking) y 3 (QX/CD82)
quedan fuera, incluyendo las DIARCO BARRIO y las DIARCO PUEBLO abastecidas por
el 82 aunque alguna tenga número menor a 300.

Las excepciones operativas adicionales se toman de
`src.sucursales_excluidas`. Esta fuente puede contener sucursales que ya estaban
fuera por su ruta al CD82; por eso la captura guarda en `pair_filter` solamente
las exclusiones que efectivamente intersectan el universo candidato de CD41 y
cuántos pares removieron. La exclusión queda congelada en esa versión: cuando
una sucursal cerrada reabre y deja de figurar en la fuente, vuelve a incorporarse
al capturar un scope nuevo; nunca se modifica retroactivamente uno anterior.

La captura debe programarse después de confirmar la finalización de la
sincronización diaria de `src.base_productos_vigentes`. En el ambiente actual
esa fuente se actualiza al mediodía; el horario definitivo de captura deberá
quedar fuera de esa ventana y depender del cierre exitoso de la sincronización,
no solamente de una hora fija.

```bash
pdd-etl scope-snapshot \
  --scope-version-uuid UUID_NUEVO \
  --version-no 5 \
  --business-date 2026-08-16 \
  --captured-by identificador_corporativo \
  --supersedes-scope-version-uuid 90dcd987-2ad6-4e4e-8d19-2ead45775d1f
```

Stock, venta diaria y PDVB rechazan un UUID que no exista o cuya membresía no
coincida con los conteos sellados. Nunca vuelven a calcular el scope desde la
tabla viva durante una corrida.

La preparación operativa interpreta tanto el stock como las órdenes de compra
como posiciones al cierre de `D-1`. Para un día operativo `D`, ambas fuentes
deben alcanzar como mínimo ese cierre; el stock conserva además la evidencia
separada de que su reconstrucción fue ejecutada en `D`.

La primera corrida carga únicamente las tres ventanas de evidencia usadas por
PDVB: reciente, anterior y estacional. No materializa innecesariamente todos
los días intermedios del año.

```bash
pdd-etl initial-backfill --business-date 2026-08-02 \
  --scope-version-uuid UUID_NUEVO \
  --model-version-uuid UUID_MODELO
```

El día de negocio debe ser el posterior al último día cerrado común. El flow se
detiene si ventas, enriquecimiento o stock no alcanzan el corte solicitado.

Después del backfill:

```bash
pdd-etl daily --business-date 2026-08-03
```

Para un rango controlado de features:

```bash
pdd-etl features --start 2026-07-01 --end 2026-07-31
```

## Prefect

### Parámetros canónicos de Inventory

Desde 0.20.7, `PDD_INVENTORY_COVERAGE_PRECHECK` (TEST) y
`PDD_INVENTORY_COVERAGE_PRECHECK_PROD` (PROD) verifican a las 17:00 ART el
scope activo y la membresía viva candidata contra Inventory. Publican un
artefacto y eventos Prefect con los pares faltantes o inactivos. El flujo diario
repite la verificación antes de calcular PDVB. Desde 0.20.15, una corrida
puede omitir hasta 1.000 pares incompletos; el par 1.001 bloquea. Los pares
omitidos quedan en la auditoría de `DAILY_DECAS` y no generan deuda ni backlog.
Las necesidades dirigidas activas sobre esos pares permanecen vigentes en su
tabla origen, pero se excluyen del backlog y se informan en su resumen.
`PDD_INVENTORY_MAX_EXCLUDED_PAIRS` permite reducir el límite; la variable
porcentual anterior se ignora. Cero exige cobertura total. Ver
[`26_continuidad_inventory_1000_20261129.md`](../documentacion/26_continuidad_inventory_1000_20261129.md)
para el procedimiento de operación, alertas y corrección.

El paquete 0.20.9 incorpora `tools/deploy_backend.sh`, que permite repetir el
despliegue en TEST y PROD con fases `stage`, `promote`, `deploy` y `status`.
La versión 0.20.16 filtra `inv_product_site.active=true` y
`inv_product_site_replenishment.active=true` al leer parámetros del diario;
vincula además la vista de planificación al mismo par de IDs. Los pares sin
vínculo activo se informan como incompletos y usan la política de exclusión
vigente. `tools/build_backend_release.py` genera el ZIP y SHA256 sin archivos
`.env` locales.
Ver los comandos específicos de cada servidor en el procedimiento citado.
Desde 0.20.10, el preflight escribe todos los pares incompletos en logs por
lotes y no oculta un bloqueo de Inventory si Prefect rechaza el artefacto o el
evento; esos canales se informan como advertencias.

Desde la versión 0.19.0, `DAILY_DECAS` deja de leer `q_dias_stock` y
`q_dias_sobre_stock` desde `diarco_data.src.base_stock_sucursal`. Para cada par
del scope congelado consulta en la base operativa
`inventory.inv_planning_parameters_v` y usa exclusivamente
`target_stock_days` y `overstock_days`.

La lectura conserva el scope PDD como autoridad de elegibilidad y exige
cobertura exacta: un producto, local o parámetro activo ausente detiene toda la
corrida antes de publicar posiciones. Cada posición guarda en `explanation` los
UUID de Inventory, la revisión, los valores y el instante capturado. La corrida
registra además `INVENTORY_PLANNING_PARAMETERS` en
`stock_management.pdd_source_snapshot`, con cantidad y checksum de la
fotografía. Stock, preparación, OC y las fórmulas DECAS conservan sus fuentes y
semántica anteriores.

`prefect.yaml` declara deployments en el pool `diarco-pdd`. TEST usa la cola
aislada `pdd-test-127`; DESA usa la cola aislada `pdd-desa`. El orquestador completo de TEST
corre a las 21:15 y la materialización operativa de DESA a las 21:00, siempre
en `America/Argentina/Buenos_Aires`.

El deployment `PDD_SGM_BRIDGE_TEST` agrega un camino temporal de envio de
importaciones PDD a SGM/Valkimia. Comienza en vista previa (`execute=false`),
con una linea por corrida y schedule inactivo. Los deployments del puente
`PDD_SGM_BRIDGE_PROD_MANUAL` y `PDD_SGM_BRIDGE_INTERVAL_PROD` se definen en
`prefect.dmz-bridge.yaml` para el worker DMZ, con un archivo de entorno PROD
independiente y el intervalo desactivado. La publicacion PROD se limita al
viaje aprobado indicado por `trip_uuid`; el puente r5 requiere ademas
`line_uuid` y limita cada ejecucion manual a una linea. La lista de proveedores
puede desactivarse con `PDD_BRIDGE_ALLOWED_SUPPLIER_IDS=ALL` y
`PDD_BRIDGE_ALLOW_ALL_SUPPLIERS=true`. Despues de verificar la primera linea,
`PDD_BRIDGE_ALLOW_BATCH_PROD=true` admite tandas de hasta 20 lineas del mismo
`trip_uuid`; no convierte el viaje en una transaccion atomica ni resuelve el
guard del backlog frente a importaciones activas. El
runtime rechaza escrituras TEST a SGM PROD y exige la ruta CONNEXA PROD a
SGM PROD fijada en el deployment. Desactivar el deployment historico
`PDD_SGM_BRIDGE_TEST_TO_PROD_MANUAL` registrado en Prefect, ya retirado del
YAML. Ver
[`documentacion/27_puente_prefect_controlado_connexa_sgm_valkimia_20261130.md`](../documentacion/27_puente_prefect_controlado_connexa_sgm_valkimia_20261130.md)
para preflight, DDL DMZ y recuperacion, y
[`documentacion/29_piloto_proveedores_puente_sgm_prod_20261205.md`](../documentacion/29_piloto_proveedores_puente_sgm_prod_20261205.md)
para la ruta y el piloto de proveedores. El estado de instalacion, IDs de
Prefect y comandos para retomar el lunes estan en
[`documentacion/30_traspaso_piloto_puente_sgm_prod_20261205.md`](../documentacion/30_traspaso_piloto_puente_sgm_prod_20261205.md).

**Puente r6 (viaje completo):** la guía vigente para PROD está en
[`31_envio_paquete_viaje_sgm_prod_20261206.md`](../documentacion/31_envio_paquete_viaje_sgm_prod_20261206.md).
El texto r5 anterior documenta la versión instalada previamente en DMZ; r6
requiere instalar el hotfix y actualizar el deployment antes de usarse.

Producción no se despliega con ese archivo. `prefect.prod.yaml` contiene
exclusivamente deployments con sufijo `_PROD`, usa la cola existente `pdd` y
entrega inicialmente inactivos los schedules. Esto evita que TEST, DESA y PROD
se sobrescriban por compartir nombres dentro del mismo Prefect Server.

Desde 0.20.2, `DAILY_DECAS` aplica también la elegibilidad capturada desde
`inventory.inv_planning_parameters_v`: un par con `product_site_active=false`
o `active_for_purchase=false` conserva posición y necesidades auditables con
estado `BLOCKED`, cantidades nulas y alertas explícitas, pero nunca contribuye
al backlog. Las necesidades dirigidas E/C/A activas sobre uno de esos pares
bloquean la publicación para exigir su regularización.

```bash
export PREFECT_API_URL=https://orquestador.connexa-cloud.com/api
prefect deploy --all
```

Para Producción, después de validar el artefacto y durante una ventana de
mantenimiento:

```bash
export PREFECT_API_URL=https://orquestador.connexa-cloud.com/api
prefect deploy --prefect-file prefect.prod.yaml --all
```

Antes de ejecutar este comando se debe confirmar su sintaxis mediante
`prefect deploy --help` en la versión instalada. La primera corrida productiva
se inicia manualmente; el schedule diario se activa sólo después de validar su
resultado.

La misma exportación debe ejecutarse en cada terminal antes de cualquier
`prefect deployment inspect`, `prefect deployment run`, `prefect flow-run` o
comando equivalente contra el orquestador de CONNEXA.

### Orquestador diario completo

Desde la versión 0.13.0 el deployment `PDD_OPERATIONAL_DAILY_MASTER` ejecuta
la cadena diaria completa:

1. consume el contrato auditado `audit.pdd_source_sync_run` que dejó READY el
   orquestador de fuentes;
2. determina el último cierre común de ventas crudas, ventas enriquecidas y
   stock LEGACY;
3. valida stock operativo, scope y frescura de OC;
4. recupera los días de features no materializados;
5. calcula y publica PDVB;
6. publica los atributos logísticos;
7. calcula posiciones y necesidades D/S;
8. consolida y publica el backlog vigente.

El refresco de `src.mv_base_oc_pendientes` pertenece al orquestador de fuentes
de `ETL_DIARCO`; este flujo operativo no vuelve a refrescar ni a sincronizar
fuentes.

Sin `business_date`, el flujo usa como fecha operativa el día posterior al
cierre común. Si esa fecha ya tiene backlog vigente para el mismo scope,
termina correctamente como `SKIPPED/NO_NEW_CLOSED_DATE`. `force=true` permite
reanudar o repetir de forma controlada la misma fecha.

Los UUID de PDVB y logística se derivan de fecha comercial, scope, modelo,
configuración y `pipeline_revision`. Los de DAILY_DECAS y backlog incorporan
además la fecha efectiva del snapshot de stock. Una repetición de la misma
revisión y el mismo snapshot reutiliza resultados compatibles sin duplicarlos;
un snapshot más nuevo genera nuevas corridas operativas sin recalcular PDVB.
Cuando cambie la lógica de una etapa y se necesite recalcular una fecha ya
procesada, se debe incrementar la revisión, por ejemplo a
`DAILY_PIPELINE_V3`. Esta revisión vuelve a calcular TEST usando los días
canónicos de Inventory; los deployments DESA permanecen en
`DAILY_PIPELINE_V2` hasta su promoción explícita.

Primera prueba completa del piloto existente:

```bash
export PREFECT_API_URL=https://orquestador.connexa-cloud.com/api
prefect deploy --all

export PREFECT_API_URL=https://orquestador.connexa-cloud.com/api
prefect deployment run \
  "PDD - Orquestador diario completo/PDD_OPERATIONAL_DAILY_MASTER" \
  --params '{
    "business_date": "2026-08-16",
    "scope_version_uuid": "f157e436-1094-431b-ae2a-8f477d780c3e",
    "model_version_uuid": "a0a35b25-628d-43f1-b651-82c97207fc60",
    "configuration_version_uuid": "2f916828-c59d-4190-a795-29ac5cfc1a66",
    "created_by": "eduardo.ettlin",
    "pipeline_revision": "DAILY_PIPELINE_V3",
    "force": true
  }' \
  --watch
```

Después de validar esa corrida, la operación normal no informa fecha ni usa
`force`; el flujo la resuelve a partir de las fuentes:

```bash
export PREFECT_API_URL=https://orquestador.connexa-cloud.com/api
prefect deployment run \
  "PDD - Orquestador diario completo/PDD_OPERATIONAL_DAILY_MASTER" \
  --watch
```

Desde la versión 0.20.0 el deployment tiene activo el schedule
`pdd-operational-daily-2115-art`: todos los días a las 22:15 de
`America/Argentina/Buenos_Aires`, con `business_date=null` y `force=false`.
Si todavía no existe un nuevo cierre común, termina de forma idempotente como
`SKIPPED/NO_NEW_CLOSED_DATE`; si una fuente necesaria está atrasada o es
inconsistente, falla antes de desplazar las publicaciones vigentes.

### Renovación automática por sucursales excluidas

En TEST y PROD, la corrida diaria programada consulta primero el último contrato
`FULL/READY` de fuentes y el binding runtime vigente. Si la única causa de
readiness bloqueado es `SCOPE_CONTAINS_EXCLUDED_BRANCHES`, o si una sucursal
antes excluida ya no figura en la fuente, captura una versión
inmutable nueva del scope, completa las ventanas de features, comprueba conteos
sellados y readiness, registra una aprobación automática auditable y activa una
revisión nueva del binding. La activación conserva modelo, configuración y
revisión del pipeline; el scope histórico permanece sin cambios. PROD se ejecuta
a las 21:00 ART y TEST a las 22:15 ART. Ambos comparten `diarco_data`: si uno
captura y aprueba el candidato, el otro reutiliza esa versión y activa su propio
binding.

La renovación se detiene si hay cualquier otro bloqueo, más de cinco
sucursales afectadas o una variación superior al 10% en artículos, número de
pares o membresía de pares. Los límites se pueden ajustar mediante
`PDD_AUTO_SCOPE_MAX_AFFECTED_BRANCHES` y
`PDD_AUTO_SCOPE_MAX_DELTA_PERCENT`. `PDD_AUTO_SCOPE_ENABLED=false` desactiva
la renovación automática si se necesita detenerla. El trabajo se serializa con un advisory lock
en `diarco_data`; si falla el backfill, la aprobación o la activación, el
binding anterior continúa activo y la siguiente corrida puede retomar el
candidato. Las ejecuciones manuales con parámetros explícitos no modifican el
binding automáticamente.

### Monitoreo semanal del modelo

`PDD_MODEL_MONITORING_WEEKLY` ejecuta un rolling backtest de las últimas ocho
semanas contra el modelo y scope del binding activo. La ventana se deriva del
último cierre común real, no de la fecha del calendario. El schedule del
domingo a las 10:00 ART se entrega inactivo hasta medir duración y consumo en
TEST. El monitoreo produce evidencia y métricas; nunca promociona ni modifica
automáticamente el modelo activo.

Desde 0.20.3, el log de cada origen separa el tiempo total de `detalle` en
`bloqueo` (espera del advisory lock de PostgreSQL), `particiones`, `sql`
(inserción del detalle) y `commit`. La diferencia entre el total y esos tiempos
incluye apertura de conexión y tareas menores. La corrida piloto de TEST del
2026-10-09 (`6d22f3c2-e6bd-41b4-9a27-b3d9e35c77dd`) completó 7 orígenes al
10% en 26 minutos y 34 segundos; el último origen consumió 576,8 segundos en
`detalle`. Los horarios de TEST y PROD permanecen inactivos mientras se valida
el costo del backtest.

La corrida TEST del 2026-10-09 al 25% (`b4c8138f-8469-4d60-8aef-20ee71ec30f8`)
terminó `FAILED`: el SQL del séptimo origen agotó el timeout de 30 minutos.
Desde 0.20.4, `predictions` se materializa una vez antes de unir las ventas
reales. La repetición controlada de siete orígenes al 25% en TEST del
2026-10-09 terminó `COMPLETED` en 12 minutos y 14 segundos: 555.268 filas de
detalle y 8.136 métricas. El `INSERT` de detalle demoró entre 14,5 y 21,7
segundos por origen, sin espera por bloqueo. El UUID analítico de esa corrida
es `a8a9d396-e7a9-4ab2-b555-7666a23907b8`.

En su muestra `COMMON_VALID` y segmento `ALL`, `PDVB_CANDIDATE` obtuvo WAPE
111,98%, frente a 108,77% de `MEAN_28` (46.414 observaciones válidas). La
diferencia también aparece en los segmentos `INTERMITTENT` y `LUMPY`. Se
requiere ampliar la ventana de evaluación antes de tomar una decisión de
modelo. El cron semanal sigue inactivo; el siguiente piloto recomendado es
21 orígenes al 25% en TEST.

El piloto de 21 orígenes del 2026-10-09 terminó `COMPLETED` en 25 minutos y
19 segundos (UUID analítico `f963551d-0374-4c91-b330-35593a6ce725`):
1.665.804 filas de detalle y 8.208 métricas. En `COMMON_VALID`/`ALL`, sobre
140.399 observaciones válidas, el WAPE fue 131,77% para `PDVB_CANDIDATE` y
128,83% para `MEAN_28`; el MAE fue 2,23 y 2,18 respectivamente. En `SPARSE`,
el WAPE fue 282,79% frente a 151,55%, con sólo 411 unidades reales en 4.508
observaciones comunes. Las exclusiones del candidato incluyen 47.287 casos de
`ACTUAL_COVERAGE_LOW` y 38.072 de `PREDICTION_BLOCKED`. Priorizar la revisión
de cobertura y sobrepronóstico en demanda escasa antes de ajustar el modelo.
El análisis pareado, las causas de exclusión y un contrafactual de mínimos por
ventana están en
[el diagnóstico de TEST](../documentacion/parametros_stock/14_diagnostico_backtest_TEST_20261009.md).
La prueba del cargador de Inventory se omite al instalar sólo el paquete backend,
porque su archivo fuente está fuera de este ZIP; en el repositorio completo se
ejecuta normalmente.

Prueba controlada de un origen en TEST, con límite de 10 minutos por sentencia:

```bash
cd /srv/PDD/backend
sudo -u pdd env HOME=/var/lib/pdd \
  PDD_ENV_PATH=/etc/connexa/pdd-test.env \
  PREFECT_API_URL=https://orquestador.connexa-cloud.com/api \
  PYTHONPATH=/srv/PDD/backend PDD_DB_STATEMENT_TIMEOUT_MS=600000 \
  /srv/PDD/.venv/bin/pdd-etl rolling-backtest \
  --origin-from 2026-10-06 --origin-to 2026-10-06 \
  --horizon 1 --max-origins 1 --mode POINT_DAILY --sample-percent 25 \
  --scope-version-uuid c533e7e7-3363-4dc3-8127-24f48fe33522 \
  --model-version-uuid a0a35b25-628d-43f1-b651-82c97207fc60
```

### Publicación diaria en DESA

Desde la versión 0.15.0 el destino operativo se selecciona con una pareja
ambiente/base validada estrictamente:

| `PDD_OPERATIONAL_TARGET_ENV` | `PDD_OPERATIONAL_PG_DB` |
| --- | --- |
| `TEST` | `connexa_platform_test` |
| `DESA` | `connexa_platform_diarco` |
| `PROD` | `connexa_platform_ms` |

PROD requiere además `PDD_OPERATIONAL_ALLOW_PRODUCTION=true`. La combinación
DESA + `connexa_platform_ms` se rechaza antes de abrir la conexión.

El archivo `.env.desa.example` se usa solamente como plantilla. En el servidor
se instala como `/etc/connexa/pdd-desa.env`, propiedad `root:pdd`, modo `0640`;
no se coloca dentro del código ni se versiona. El worker DESA debe ser
independiente y usar el virtualenv propio de PDD:

```text
Environment="PDD_ENV_PATH=/etc/connexa/pdd-desa.env"
ExecStart=/srv/PDD/.venv/bin/prefect worker start \
  --name "pdd-diarco-desa" \
  --pool "diarco-pdd" \
  --work-queue "pdd-desa" \
  --limit 1
```

Antes de la primera publicación se valida el entorno y se despliegan las
definiciones:

```bash
export PDD_ENV_PATH=/etc/connexa/pdd-desa.env
python tools/validate_operational.py

export PREFECT_API_URL=https://orquestador.connexa-cloud.com/api
prefect deploy --all

export PREFECT_API_URL=https://orquestador.connexa-cloud.com/api
prefect deployment run \
  "PDD - Publicacion operativa diaria DESA/PDD_OPERATIONAL_PUBLISH_DESA_DAILY" \
  --params '{"force": true}' \
  --watch
```

Desde la versión 0.18.0 `PDD_OPERATIONAL_PUBLISH_DESA_DAILY` corre a las 21:00.
No ejecuta features ni calcula PDVB. Deriva el UUID exacto que debió generar
`PDD_OPERATIONAL_DAILY_MASTER` para la misma fecha, scope, modelo,
configuración y `DAILY_PIPELINE_V2`; luego exige que esa corrida cubra todo el
scope y tenga todas sus filas marcadas como publicadas. La tarea de espera
reintenta seis veces cada diez minutos, por lo que tolera que TEST termine más
tarde sin seleccionar una corrida distinta.

Superada esa barrera, DESA ejecuta solamente:

1. publicación PDVB en su propia base operativa;
2. snapshot logístico;
3. posiciones y necesidades D/S;
4. consolidación del backlog vigente.

El flujo valida por código `PDD_OPERATIONAL_TARGET_ENV=DESA`, usa la cola
`pdd-desa` y es idempotente. Si el backlog de la fecha ya está vigente termina
`SKIPPED/NO_NEW_CLOSED_DATE`. El deployment anterior
`PDD_OPERATIONAL_DAILY_MASTER_DESA` permanece sin schedule únicamente como
herramienta manual de contingencia; no debe automatizarse porque recalcula
features y PDVB sobre `diarco_data`.

`source_calculation_run_uuid` queda disponible sólo para una recuperación
manual explícita. Aunque se informe, se siguen validando fecha, scope, modelo,
CD, cobertura total y publicación completa.

Desde la versión 0.15.1 una misma corrida analítica puede publicarse en más de
un ambiente. `diarco_data` conserva como marcador el primer lote que publicó la
corrida; el lote y el linaje autoritativos de cada destino permanecen en sus
tablas `stock_management.pdd_pdvb_publication_batch` y
`stock_management.pdd_calculation_run`. Una reejecución reutiliza una
publicación destino completa y no vuelve a insertar el detalle.

### Datos E/C/A simulados para el frontend

La versión 0.16.0 incorpora un generador transitorio de necesidades dirigidas
para probar el circuito completo antes de que el backend Java implemente sus
comandos. Está bloqueado por código fuera de `DESA`; no puede ejecutarse en TEST
ni PROD. Inserta tres cabeceras `ACTIVE` auditadas en
`pdd_directed_need`, sus líneas en `pdd_directed_need_line` y la versión inicial
en `pdd_directed_need_version`.

El lote predeterminado crea seis líneas por tipo y dos pares compartidos por
E/C/A. La primera línea de cada tipo queda `PARTIAL`; las restantes, `OPEN`.
Después valida vigencia, aprobación, balances y pertenencia al scope de la
corrida `DAILY_DECAS` vigente. Finalmente ejecuta el consolidador real, que:

1. combina D/S calculadas con E/C/A simuladas;
2. estima bultos, pallets, peso y volumen con el snapshot logístico;
3. registra la atribución de cada fuente;
4. reemplaza de forma transaccional la foto de
   `stock_management.pdd_current_backlog_line`.

La cantidad E/C/A no se pronostica: es una entrada dirigida. Las estimaciones
estadísticas siguen correspondiendo a D/S; en esta etapa se estiman sus
magnitudes logísticas para la consolidación.

Ejecución directa en el servidor:

```bash
export PDD_ENV_PATH=/etc/connexa/pdd-desa.env
pdd-etl simulate-directed-needs \
  --batch-code FRONTEND_20260819_01 \
  --created-by eduardo.ettlin \
  --lines-per-type 6 \
  --shared-pairs 2
```

Ejecución mediante Prefect, siempre sin schedule:

```bash
export PREFECT_API_URL=https://orquestador.connexa-cloud.com/api
prefect deployment run \
  "PDD - Simular ECA y publicar backlog DESA/PDD_SIMULATE_ECA_DESA_MANUAL" \
  --params '{
    "batch_code": "FRONTEND_20260819_01",
    "created_by": "eduardo.ettlin",
    "lines_per_type": 6,
    "shared_pairs": 2
  }' \
  --watch
```

`batch_code` es una clave idempotente. Repetir el mismo código y parámetros no
duplica cabeceras, líneas ni la publicación; cambiar los parámetros con el mismo
código se rechaza. Para generar otro escenario se usa un código nuevo. Los
controles posteriores están en
`contracts/sql/simulated_eca_validation.sql` y deben ejecutarse sobre
`connexa_platform_diarco`.

## Backtest rolling-origin

La versión 0.6.0 extiende el backtest reproducible que genera una estimación para
cada fecha de origen y usa solamente observaciones anteriores a esa fecha. Antes
de instalarla se debe aplicar, con `ON_ERROR_STOP`, la migración:

```text
PDD - Migracion Analitica Backtest Intermitente v2.5.sql
```

La v2.5 se aplica después de la v2.4 y conserva las observaciones ya generadas.
Las identifica como `POINT_DAILY`, completa sus campos compatibles y amplía las
restricciones de estimadores. No borra ni recalcula el piloto anterior.

```sql
SELECT count(*) FROM datamart.dm_pdd_pdvb_backtest_detail;
```

El proceso compara siete estimadores sobre las mismas features basales y de
disponibilidad:

- `PDVB_CANDIDATE`: modelo del binding runtime activo o del UUID explícito de
  una corrida candidata;
- `MEAN_28`: media servible de la ventana reciente;
- `ALGO_01_GROWTH`: factores 0,8/0,1/0,2 sin normalizar; la suma 1,1 representa
  el crecimiento intencional usado en FORECAST;
- `ALGO_01_NORMALIZED`: los mismos factores normalizados por ventanas
  disponibles, para aislar estadísticamente el efecto del uplift.
- `OCCURRENCE_SIZE`: probabilidad ponderada de ocurrencia por tamaño medio de
  una venta positiva; separa explícitamente frecuencia y magnitud.
- `CROSTON_SBA`: Croston con corrección SBA y `alpha=0,10`, calculado con días
  servibles de las ventanas anterior y reciente.
- `HYBRID_EXPERIMENTAL`: usa Croston/SBA en regímenes intermitentes, lumpies o
  con evidencia escasa; conserva PDVB para los demás y ALGO_01 normalizado sólo
  como recuperación de bloqueados.

La segmentación usa ADI=1,32 y CV²=0,49 como umbrales configurables y genera
métricas adicionales por `DEMAND_REGIME`, `RUBRO` y `SUBRUBRO_1`. Es una capa
experimental: no modifica el cálculo ni la publicación de `PDVB_CANDIDATE`.

Primero conviene ejecutar un piloto corto. Con fuentes cerradas hasta
`2026-08-11`, un ejemplo evaluable a horizonte 1 es:

```bash
pdd-etl rolling-backtest \
  --origin-from 2026-08-04 \
  --origin-to 2026-08-10 \
  --horizon 1 \
  --mode POINT_DAILY \
  --scope-version-uuid 90dcd987-2ad6-4e4e-8d19-2ead45775d1f \
  --model-version-uuid a0a35b25-628d-43f1-b651-82c97207fc60
```

`POINT_DAILY` evalúa solamente el día `origen+h`, útil para comprobar la
estabilidad diaria. `CUMULATIVE` evalúa la necesidad total desde `origen+1`
hasta `origen+h`; si hay días no servibles, exige por defecto 70% de cobertura
y escala la demanda basal observada a la ventana completa. Para un piloto común
de siete orígenes, con fuentes cerradas hasta 2026-08-11:

```bash
for horizon in 7 14 28; do
  pdd-etl rolling-backtest \
    --origin-from 2026-07-08 \
    --origin-to 2026-07-14 \
    --horizon "$horizon" \
    --mode CUMULATIVE \
    --actual-min-coverage 0.70 \
    --scope-version-uuid 90dcd987-2ad6-4e4e-8d19-2ead45775d1f \
    --model-version-uuid a0a35b25-628d-43f1-b651-82c97207fc60
done
```

El mismo rango de orígenes permite comparar horizontes sin cambiar la cohorte y
el mayor final de evaluación es 2026-08-11. Cada horizonte genera una corrida
independiente. Tras validar volumen y tiempos, el piloto diario de 28 orígenes
puede ejecutarse con `--origin-from 2026-07-14 --origin-to 2026-08-10`.

El flow carga automáticamente la unión de las ventanas estacionales, recientes,
anteriores y los días reales a evaluar. El límite predeterminado es 120 fechas
de origen para impedir una carga masiva accidental.

Desde 0.6.0 cada conexión envía keepalives y cada sentencia tiene un límite
predeterminado de 30 minutos. El detalle experimental materializa un único
escaneo acotado de las ventanas históricas y otro de la ventana real, evitando
la multiplicación de lecturas que causó la corrida huérfana anterior. Cada
origen informa por separado la duración del cálculo PDVB y del detalle.

La versión 0.6.1 agrega `--sample-percent`. El muestreo es determinístico por
artículo: un artículo seleccionado conserva todas sus sucursales y la cohorte
es idéntica para cada origen y estimador. Se recomienda 25% para la última
calibración inicial; el valor predeterminado 100 conserva el comportamiento
exhaustivo.

La cabecera y el avance quedan en `dm_pdd_pdvb_backtest_run`; el detalle por
estimador en `dm_pdd_pdvb_backtest_detail`; y las métricas en
`dm_pdd_pdvb_backtest_metric`.

### Retención del detalle de backtest

El detalle de corridas terminadas (`COMPLETED` o `FAILED`) se conserva durante
21 días desde `completed_at` (UTC). La cabecera y las métricas agregadas se
conservan para auditoría. Las corridas `RUNNING` quedan excluidas. El campo
`detail_row_count` sigue representando las filas generadas originalmente;
`parameters.detail_purged_at` registra la depuración efectuada.

Revisar el impacto en TEST antes del primer borrado:

```bash
sudo -u pdd env HOME=/var/lib/pdd PDD_ENV_PATH=/etc/connexa/pdd-test.env \
  /srv/PDD/.venv/bin/pdd-etl backtest-retention
```

Después de revisar la lista de UUID y el conteo real `current_detail_rows`,
ejecutar `pdd-etl backtest-retention --apply`. El borrado se realiza por fecha
de evaluación, en transacciones separadas; al finalizar cada corrida verifica
que no queden filas y registra el momento de depuración. Si se interrumpe,
volver a ejecutar el mismo comando. La operación no borra métricas ni
cabeceras, ni toca `dm_pdd_pdvb_estimate_detail`. El deployment
`PDD_BACKTEST_RETENTION_DAILY` tiene cron diario 08:00 ART activo en TEST.
El equivalente de PROD permanece inactivo porque ambos ambientes usan la
misma `diarco_data`; sólo debe ejecutarse uno de los dos cronogramas.

El borrado libera filas para reutilización; PostgreSQL no reduce de inmediato
el tamaño físico de una partición. Si una partición queda completamente vacía,
un administrador puede truncarla tras bloquearla y volver a verificar el
conteo. La estructura de la partición permanece disponible para futuras
corridas sobre ese mes.

```sql
SELECT calculation_run_uuid, status, origin_from, origin_to,
       completed_origin_count, origin_count, detail_row_count,
       metric_row_count, error_message
FROM datamart.dm_pdd_pdvb_backtest_run
ORDER BY started_at DESC
LIMIT 5;

SELECT estimator_code, sample_code, metric_code, metric_value,
       sample_size, expected_count, prediction_count,
       eligible_actual_count, zero_actual_count
FROM datamart.dm_pdd_pdvb_backtest_metric
WHERE calculation_run_uuid = 'UUID_CORRIDA'
  AND evaluation_mode = 'CUMULATIVE'
  AND segment_type = 'ALL'
  AND segment_id = 'ALL'
ORDER BY sample_code, metric_code, estimator_code;
```

El conteo esperado del detalle se controla sin valores fijos:

```sql
SELECT
    r.calculation_run_uuid,
    r.status,
    r.evaluation_mode,
    r.forecast_horizon_days,
    r.detail_row_count,
    r.origin_count::bigint * s.pair_count
        * cardinality(r.estimator_codes) AS detalle_esperado,
    r.metric_row_count
FROM datamart.dm_pdd_pdvb_backtest_run AS r
INNER JOIN datamart.dm_pdd_scope_version AS s
    USING (scope_version_uuid)
WHERE r.calculation_run_uuid = 'UUID_CORRIDA';

SELECT
    count(*) FILTER (
        WHERE evaluation_window_start > evaluation_date
           OR actual_window_days <> evaluation_date - evaluation_window_start + 1
    ) AS ventanas_invalidas,
    count(*) FILTER (
        WHERE actual_eligible_days > actual_window_days
           OR actual_availability_coverage NOT BETWEEN 0 AND 1
    ) AS coberturas_invalidas,
    count(*) FILTER (WHERE predicted_horizon_units < 0) AS pronosticos_negativos,
    count(*) FILTER (
        WHERE status = 'VALID'
          AND (actual_basal_units IS NULL OR predicted_horizon_units IS NULL)
    ) AS validos_incompletos
FROM datamart.dm_pdd_pdvb_backtest_detail
WHERE calculation_run_uuid = 'UUID_CORRIDA';
```

`OWN_VALID` mide cada estimador sobre sus casos utilizables. `COMMON_VALID` es
la comparación rectora: todos los estimadores se evalúan sobre exactamente los
mismos pares y fechas. WAPE y BIAS no se emiten cuando la suma real es cero. El
BIAS se define como `100 × sum(real - pronóstico) / sum(real)`: positivo indica
subpronóstico y negativo, sobrepronóstico.

## Publicación operativa para el frontend

`stock_management` es compartido con otros módulos de CONNEXA. Todas las
entidades propias de este proyecto usan el prefijo `pdd_`; por ejemplo,
`stock_management.pdd_item_logistics_snapshot` y
`stock_management.pdd_pdvb_current`.

En una base operativa existente con nombres anteriores se aplica, con
`ON_ERROR_STOP`, la migración no destructiva
`PDD - Migracion Operativa Prefijo PDD v2.6.sql`. En una instalación nueva se
ejecutan primero los DDL Core y DECAS vigentes, que ya crean nombres `pdd_*`.

Para publicar en TEST deben configurarse credenciales independientes de las de
`diarco_data`:

```text
PDD_OPERATIONAL_PG_HOST=186.158.182.223
PDD_OPERATIONAL_PG_PORT=5432
PDD_OPERATIONAL_PG_DB=connexa_platform_test
PDD_OPERATIONAL_PG_USER=...
PDD_OPERATIONAL_PG_PASSWORD=...
PDD_OPERATIONAL_TARGET_ENV=TEST
PDD_OPERATIONAL_ALLOW_PRODUCTION=false
```

Para DESA se instala desde la plantilla `.env.desa.example`: host `186.158.182.122`, base
`connexa_platform_diarco`, usuario `connexa_platform_user` y
`PDD_OPERATIONAL_TARGET_ENV=DESA`. La contraseña se configura sólo en el
servidor.

Antes de publicar:

```bash
python tools/validate_operational.py
```

La primera publicación toma una corrida PDVB completa y validada. En una única
transacción de la base destino registra modelo y scope, carga staging, verifica
conteo y SHA-256, persiste la historia compacta, actualiza `pdd_pdvb_current` y
genera incidencias para los pares bloqueados. Al final marca el linaje en
`diarco_data` y puede repetirse sin duplicar datos:

```bash
pdd-etl publish-pdvb \
  --calculation-run-uuid 34aa9ca9-8ab1-40ad-ab62-2ba1cd25ba77 \
  --created-by eduardo.ettlin
```

### Fuente canónica y snapshot logístico V2

Antes de calcular necesidades se publican los atributos logísticos congelados
del artículo. La carga toma todos los artículos de la versión de scope (también
los que todavía no tienen un par ruteado), consume exclusivamente
`src.v_base_articulos_logistica_actual` y registra una corrida `DATA_PREP`, su
`pdd_source_snapshot` y el detalle en `pdd_item_logistics_snapshot`. La corrida
se identifica con `formula_version = ITEM_LOGISTICS_V2`.

Reglas principales:

- `units_per_package`: `q_unidades_por_bulto` positivo;
- `packages_per_pallet`: `q_bultos_por_pallet` positivo;
- `unit_weight_kg`: peso bruto unitario, o peso bruto del bulto dividido por
  sus unidades; solamente como último fallback se usa peso neto confirmado;
- `unit_volume_m3`: `q_volumen_unitario_m3` de la vista canónica;
- los cuatro estados por eje y las incidencias se publican explícitamente;
- un atributo ausente se mantiene `NULL`: nunca se reemplaza por cero.

El campo LEGACY `src.base_productos_vigentes.q_peso_unit_art` no se utiliza. Al
21/08/2026 peso y volumen todavía esperan confirmación GS1, por lo que el
resultado esperado es `weight_quality_status = MISSING`,
`volume_quality_status = MISSING` y `quality_status = PARTIAL`. Esto permite
redondear bultos y pallets sin presentar una cubicación ficticia por peso o
volumen.

La fecha `2026-08-16` es la primera fecha operativa posterior al cierre de
ventas confirmado hasta `2026-08-15`:

```bash
pdd-etl publish-item-logistics \
  --business-date 2026-08-16 \
  --scope-version-uuid f157e436-1094-431b-ae2a-8f477d780c3e \
  --created-by eduardo.ettlin
```

`--calculation-run-uuid` es opcional. Si se informa, una repetición idéntica es
idempotente; si se omite, el proceso genera y devuelve el UUID.

Antes de materializar `pdd_branch_stock_position` y
`pdd_cd_stock_position`, ejecutar el diagnóstico contra la misma fecha cerrada:

```bash
pdd-etl stock-readiness \
  --expected-through 2026-08-15 \
  --scope-version-uuid f157e436-1094-431b-ae2a-8f477d780c3e
```

El resultado solo será `READY` si la fuente de stock alcanza esa fecha y el
último snapshot cubre todos los pares artículo–sucursal y todos los artículos
del CD 41, sin duplicados, stock físico nulo ni entradas negativas. La fecha
comercial puede ser anterior al snapshot: ambas quedan registradas por
separado. La vista materializada canónica de OC también debe estar actualizada.
Desde la versión
`0.12.0`, `src.mv_base_oc_pendientes` reemplaza —no se suma— al campo LEGACY
`base_stock_sucursal.pedido_pendiente`.

La vista ya expresa `pendientes` en la unidad operativa: unidades base para
artículos comunes y peso para los vendidos por peso. El proceso conserva solo
filas con `pendientes > 0` y las agrega por artículo–destino. Los valores
negativos se excluyen como anomalías de sobrecumplimiento y quedan contados en
el diagnóstico y en `pdd_source_snapshot.detail`. Las OC con destino sucursal
alimentan `pdd_branch_stock_position.direct_po_inbound`; las destinadas al CD
41 alimentan `pdd_cd_stock_position.open_po_on_time`. Como la vista no contiene
fecha comprometida, todavía no es posible separar `open_po_on_time` de
`open_po_overdue`.

`transito_pendiente` continúa mapeando el tránsito desde CD.
`transfer_pendiente` queda deliberadamente sin mapear: el proceso LEGACY lo
trata como entrada futura y el campo operativo
`confirmed_transfer_pending` es sustractivo.

### Corrida DAILY_DECAS piloto

La versión `0.12.0` construye en una única transacción las posiciones de stock
de sucursal, las necesidades automáticas D/S y la posición informativa del CD:

```bash
pdd-etl daily-decas \
  --business-date 2026-08-16 \
  --stock-date 2026-08-18 \
  --scope-version-uuid f157e436-1094-431b-ae2a-8f477d780c3e \
  --pdvb-calculation-run-uuid 8ee3dcae-eca6-4eb7-8440-c477e2e9aa1a \
  --logistics-calculation-run-uuid UUID_CORRIDA_LOGISTICA \
  --configuration-version-uuid 2f916828-c59d-4190-a795-29ac5cfc1a66 \
  --calculation-run-uuid UUID_NUEVA_CORRIDA_DIARIA \
  --created-by eduardo.ettlin
```

`business-date` identifica la fecha comercial de PDVB y de las necesidades.
`stock-date` identifica la fotografía física efectivamente utilizada. El flujo
maestro selecciona esta última a partir del diagnóstico `READY`; una ejecución
manual debe informarla expresamente para conservar reproducibilidad.

La configuración `PDD_DAILY_DECAS_TEST_PILOT` se persiste como `DRAFT`. Usa
`dias_preparacion`, `q_dias_stock` y `q_dias_sobre_stock` de
`src.base_stock_sucursal`. Cuando `dias_preparacion` falta o no es positivo,
aplica un fallback explícito de 15 días y marca la posición `WARN`.

Las ventas especiales comprometidas y las transferencias confirmadas se
mantienen transitoriamente en cero hasta ratificar su fuente y semántica. Las
órdenes de compra pendientes se informan provisionalmente como on-time; las
filas afectadas conservan la alerta `PO_DUE_CLASSIFICATION_PENDING`.

Las fórmulas piloto son:

```text
D = max(Stock Máximo - Stock Neto, 0)
S = max((Stock Máximo + Sobre Stock) - max(Stock Neto, 0), 0) - D
```

Ambas cantidades se redondean hacia arriba al factor de compra. Este contrato
es apto para Test y para habilitar el desarrollo frontend; requiere
ratificación funcional antes de promoverse a Producción.

### Publicación del backlog DECAS vigente

La versión `0.10.0` consolida los saldos positivos D/E/C/A/S en
`stock_management.pdd_current_backlog_line` y conserva su trazabilidad en
`stock_management.pdd_backlog_source_allocation`. D/S provienen de una corrida
`DAILY_DECAS` vigente; E/C/A se incorporan solamente cuando existen necesidades
dirigidas `ACTIVE` y líneas con saldo abierto. El publicador no crea E/C/A ni
transforma decisiones comerciales en demanda automática.

```bash
pdd-etl publish-backlog \
  --daily-calculation-run-uuid UUID_CORRIDA_DAILY_DECAS \
  --calculation-run-uuid UUID_NUEVA_PUBLICACION \
  --created-by eduardo.ettlin
```

La tabla es una proyección vigente, no un segundo maestro: conserva el
`backlog_line_uuid` del mismo grano CD–sucursal–artículo–proveedor e incrementa
`row_version` en cada nueva foto. Las líneas que dejan de tener saldo se retiran
de la proyección. La publicación completa ocurre en una sola transacción; una
falla no desplaza la foto anterior.

La atribución inicial se versiona como `DECAS_ATTRIBUTION_V1` y ordena E vencida,
E vigente, C, D, A y S; dentro de cada nivel usa fecha objetivo, antigüedad e ID.
Los factores logísticos incompletos no ocultan el backlog: publican la línea con
`freshness_status = 'INCOMPLETE'` y una alerta explícita.

Hasta implementar la conciliación de eventos Valkimia, el proceso exige que no
existan importaciones `PENDING`, `ACCEPTED` o `PARTIAL`. Esta barrera evita
publicar un saldo que ignore pipeline activo.

Controles posteriores:

```sql
SELECT r.calculation_run_uuid,r.business_date,r.status,r.is_current,
       r.input_row_count,r.output_row_count,r.warning_count,r.summary
FROM stock_management.pdd_calculation_run r
WHERE r.run_type='PUBLISH' AND r.scope_id='41:BACKLOG'
ORDER BY r.created_at DESC
LIMIT 5;

SELECT snapshot_version,business_date,freshness_status,count(*) AS lineas,
       sum(d_open_quantity) AS d,sum(e_open_quantity) AS e,
       sum(c_open_quantity) AS c,sum(a_open_quantity) AS a,
       sum(s_open_quantity) AS s,sum(total_open_quantity) AS total
FROM stock_management.pdd_current_backlog_line
GROUP BY snapshot_version,business_date,freshness_status
ORDER BY freshness_status;

SELECT a.source_type,count(*) AS fuentes,
       sum(a.contributed_quantity-a.prepared_allocated_quantity) AS saldo_atribuido
FROM stock_management.pdd_backlog_source_allocation a
GROUP BY a.source_type
ORDER BY a.source_type;
```

El deployment manual es `PDD_PUBLISH_BACKLOG_TEST_MANUAL`.

Desde 0.8.0 el diagnóstico cruza además `src.sucursales_excluidas`. Si un scope
anterior todavía contiene una sucursal hoy excluida, informa
`SCOPE_CONTAINS_EXCLUDED_BRANCHES`, `excluded_branch_pairs` y la lista de
sucursales; los faltantes restantes se informan por separado en
`unexplained_missing_pairs`. La corrección es capturar una versión nueva del
scope, no imputar stock cero ni alterar la versión histórica.

Controles posteriores a la publicación logística:

```sql
SELECT r.calculation_run_uuid, r.business_date, r.status, r.is_current,
       r.input_row_count, r.output_row_count, r.warning_count,
       r.input_checksum, r.output_checksum
FROM stock_management.pdd_calculation_run AS r
WHERE r.run_type = 'DATA_PREP'
ORDER BY r.created_at DESC
LIMIT 5;

SELECT l.quality_status, count(*) AS registros
FROM stock_management.pdd_item_logistics_snapshot AS l
JOIN stock_management.pdd_calculation_run AS r
  ON r.calculation_run_id = l.calculation_run_id
WHERE r.calculation_run_uuid = 'UUID_CORRIDA'
GROUP BY l.quality_status
ORDER BY l.quality_status;

SELECT l.packaging_quality_status, l.weight_quality_status,
       l.volume_quality_status, l.pallet_quality_status,
       count(*) AS registros
FROM stock_management.pdd_item_logistics_snapshot AS l
JOIN stock_management.pdd_calculation_run AS r
  ON r.calculation_run_id = l.calculation_run_id
WHERE r.calculation_run_uuid = 'UUID_CORRIDA'
GROUP BY l.packaging_quality_status, l.weight_quality_status,
         l.volume_quality_status, l.pallet_quality_status
ORDER BY registros DESC;

SELECT count(*) FILTER (WHERE source_logistics_id IS NULL) AS sin_fuente,
       count(*) FILTER (WHERE unit_weight_kg IS NOT NULL
                         AND weight_quality_status = 'MISSING') AS peso_inconsistente,
       count(*) FILTER (WHERE unit_volume_m3 IS NOT NULL
                         AND volume_quality_status = 'MISSING') AS volumen_inconsistente,
       count(*) FILTER (WHERE quality_issue_codes IS NULL
                         OR attributes IS NULL) AS contrato_incompleto
FROM stock_management.pdd_item_logistics_snapshot AS l
JOIN stock_management.pdd_calculation_run AS r
  ON r.calculation_run_id = l.calculation_run_id
WHERE r.calculation_run_uuid = 'UUID_CORRIDA';

SELECT s.source_code, s.physical_relation, s.as_of_ts, s.row_count,
       s.status, s.checksum
FROM stock_management.pdd_source_snapshot AS s
JOIN stock_management.pdd_calculation_run AS r
  ON r.calculation_run_id = s.calculation_run_id
WHERE r.calculation_run_uuid = 'UUID_CORRIDA';
```

El mismo control, seleccionando automáticamente la última corrida V2 vigente,
está disponible en `contracts/sql/item_logistics_v2_validation.sql`.

Los despliegues manuales equivalentes son
`PDD_PUBLISH_ITEM_LOGISTICS_TEST_MANUAL`,
`PDD_PUBLISH_ITEM_LOGISTICS_DESA_MANUAL` y `PDD_STOCK_READINESS_MANUAL`.

La incorporación de la fuente canónica cambia las entradas y la huella del
snapshot. Por eso el orquestador usa `DAILY_PIPELINE_V2`: no se debe forzar una
corrida V2 con los UUID determinísticos generados anteriormente por
`DAILY_PIPELINE_V1`.

El destino predeterminado continúa siendo TEST. DESA debe declararse
explícitamente y coincidir con `connexa_platform_diarco`. Publicar en
`connexa_platform_ms` requiere ambiente `PROD` y además
`PDD_OPERATIONAL_ALLOW_PRODUCTION=true`; no debe habilitarse durante el piloto.

## Idempotencia y concurrencia

- Desde 0.20.14, los masters diarios de TEST y PROD comparten un turno exclusivo
  en `diarco_data`. La espera maxima es 15 minutos; si sigue ocupado, la
  segunda corrida termina con `SOURCE_DAILY_MASTER_BUSY` y se puede reintentar.
  El flow tiene un limite de 150 minutos y su proceso hijo se termina a los
  165 minutos como respaldo. Las conexiones PostgreSQL limitan cada sentencia
  a 30 minutos, la espera por locks a 30 segundos, la transaccion inactiva a
  10 minutos y la apertura de conexion a 10 segundos.
- `python tools/inspect_db_contention.py` informa sesiones PDD largas, esperas
  por locks y otros procesos bloqueados por PDD. Es de solo lectura; para ver
  sesiones de todos los usuarios, la cuenta de diagnostico necesita
  `pg_read_all_stats` o privilegios equivalentes.
- Las particiones se crean por mes con `CREATE TABLE IF NOT EXISTS` y advisory
  locks transaccionales.
- Stock y venta diaria usan `ON CONFLICT ... DO UPDATE` solo si cambió el hash.
- La membresía del scope se inserta una sola vez; un UUID no puede recapturarse.
- PDVB y backtest son snapshots: una nueva corrida usa otro UUID y no modifica
  la corrida anterior.
- Cada job tiene un advisory lock para impedir dos escrituras simultáneas del
  mismo tipo.

## Contrato HTTP para frontend

Desde la versión 0.14.0 este paquete no expone una API productiva. Python y
Prefect quedan limitados al ETL, cálculo y publicación de entidades PDD.

El contrato de las 15 operaciones se mantiene en
`contracts/pdd-frontend-openapi-v1.yaml`, con base pública
`/connexa/api/v1/pdd`. Debe implementarlo el microservicio Java Stock
Management que consume la librería `connexa-platform-lib-model-stock-management`.

```bash
python tools/validate_frontend_contract.py
python tools/run_frontend_mock.py --port 4010
```

El mock sirve solo para desarrollo frontend y pruebas de contrato; no accede a
PostgreSQL, no sustituye el backend Java y no debe desplegarse como servicio.
Ver `../PDD - Especificacion Implementacion API Java Stock Management v1.0.md`.

## Validación sin carga

```bash
python tools/validate_sql.py
python -c "from prefect.utilities.importtools import load_script_as_module; load_script_as_module('pdd_backend/flows/analytical.py'); print('OK carga Prefect')"
```

El validador usa `EXPLAIN` para los cuatro INSERT y crea particiones futuras
dentro de una transacción que finaliza con rollback.

## Observaciones de Fase 1

- `procesado_ok` de t710 se conserva como linaje, pero no filtra registros.
- Stock positivo habilita un cero de venta como día servible.
- Stock cero/negativo excluye el día sin venta.
- Venta positiva permite inferir disponibilidad aunque falte el snapshot.
- Una fecha sin ventas no se genera hasta superar el gate de cierre común.
- Promociones con enriquecimiento usan `venta_basal`/`venta_promocional`.
- Una promoción detectada solo por flags y sin enriquecimiento se excluye del
  PDVB para no convertirla en un cero basal artificial.
