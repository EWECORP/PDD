# Continuidad de PDD ante pares Inventory incompletos (0.20.15)

## Regla operativa

El precheck y el master diario evalúan la cobertura Inventory del scope que
van a usar. Con 0 pares incompletos informan `READY`. Con 1 a 1.000 informan
`WARNING_CONTINUE` y el master sigue. Con 1.001 o más informan `BLOCKED` y
se detiene la planificación antes de calcular. Ya no se aplica el antiguo
límite de 0,5% del scope.

Cada par incompleto queda fuera de `DAILY_DECAS`, de la deuda logística y del
backlog. El resumen de `stock_management.pdd_calculation_run` conserva
`excluded_inventory_pairs` con artículo, sucursal y motivo. Si una necesidad
dirigida E/C/A activa corresponde a uno de esos pares, **no se cancela ni se
modifica en origen**: se omite del backlog publicado y se registra en
`excluded_directed_lines` con motivo `INVENTORY_INCOMPLETE`. El precheck la
informa en logs. Los operadores deben corregir el parámetro y revisar la
necesidad antes de reintentarla. No se crean parámetros Inventory ficticios.

`PDD_INVENTORY_MAX_EXCLUDED_PAIRS` puede reducir el límite entre 0 y 1.000;
sin esa variable el valor es 1.000. La antigua
`PDD_INVENTORY_MAX_EXCLUDED_PERCENT` se ignora. El script de despliegue
verifica que el valor efectivo sea 1.000 y detiene `stage` si algún archivo
de entorno conserva un override menor. En tal caso, cambiar únicamente
`PDD_INVENTORY_MAX_EXCLUDED_PAIRS` a `1000` o quitar esa línea del archivo
`/etc/connexa/pdd-test.env` o `/etc/connexa/pdd-prod.env`, según el servidor.

Esta regla resuelve solo la cobertura Inventory. Otras validaciones de fuentes,
scope, base de datos y conciliación Valkimia pueden detener el master por su
propia causa.

## Evidencia que motivó el cambio

Con el scope de 38.629 pares del 28/11, la auditoría de solo lectura encontró
260 incompletos en TEST y 115 en PROD. Las listas están en
`data/auditorias_inventory_20261129/` y el diagnóstico de origen está en
`documentacion/25_diagnostico_cobertura_inventory_20261129.md`. Esas cifras
son una foto de ese momento, no un resultado garantizado para la siguiente
corrida. Los pares omitidos deben seguir corregidos en Inventory para volver
a participar en la planificación.

## Despliegue

Copiar `pdd-backend-0.20.15.zip` y `pdd-backend-0.20.15.zip.sha256` a `/tmp`
de TEST. En el servidor de TEST:

```bash
cd /tmp
tr -d '\r' < pdd-backend-0.20.15.zip.sha256 | sha256sum -c -
unzip -p pdd-backend-0.20.15.zip tools/deploy_backend.sh > pdd-deploy-0.20.15.sh
test -s pdd-deploy-0.20.15.sh && bash -n pdd-deploy-0.20.15.sh
sudo bash /tmp/pdd-deploy-0.20.15.sh TEST 0.20.15 stage
sudo bash /tmp/pdd-deploy-0.20.15.sh TEST 0.20.15 promote
sudo bash /tmp/pdd-deploy-0.20.15.sh TEST 0.20.15 deploy
sudo bash /tmp/pdd-deploy-0.20.15.sh TEST 0.20.15 status
```

Revisar `STAGED_OK`, `PROMOTED_OK`, `DEPLOYED_OK` y
`INVENTORY_EXCLUSION_LIMIT effective=1000 expected=1000`. `stage` ejecuta
pytest y las validaciones SQL/operacionales. Hacer una corrida manual de
`PDD_INVENTORY_COVERAGE_PRECHECK` y luego
`PDD_OPERATIONAL_DAILY_MASTER` en TEST. Verificar `WARNING_CONTINUE` si hay
entre 1 y 1.000 pares incompletos, `DAILY_DECAS` completo, cantidad omitida
en su resumen y cantidad de líneas dirigidas omitidas en el resumen del
backlog. Si la cobertura se reparó, el estado esperado es `READY`.

Una vez validado TEST, copiar los mismos dos archivos a `/tmp` de PROD. Como
`root`, ejecutar:

```bash
cd /tmp
tr -d '\r' < pdd-backend-0.20.15.zip.sha256 | sha256sum -c -
unzip -p pdd-backend-0.20.15.zip tools/deploy_backend.sh > pdd-deploy-0.20.15.sh
test -s pdd-deploy-0.20.15.sh && bash -n pdd-deploy-0.20.15.sh
bash /tmp/pdd-deploy-0.20.15.sh PROD 0.20.15 stage
bash /tmp/pdd-deploy-0.20.15.sh PROD 0.20.15 promote
bash /tmp/pdd-deploy-0.20.15.sh PROD 0.20.15 deploy
bash /tmp/pdd-deploy-0.20.15.sh PROD 0.20.15 status
```

Ejecutar precheck y master PROD en una ventana sin otro master sobre el mismo
servidor/base. Confirmar resultados y resumen antes de dar el cambio por
cerrado. El despliegue TEST conserva el cron efectivo de las 23:35 ART; PROD
mantiene el suyo de las 21:00 ART. El script conserva el backend anterior
como `backend.prev-<timestamp>` para eventual reversión.
