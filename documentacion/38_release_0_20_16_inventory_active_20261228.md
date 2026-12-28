# Release PDD 0.20.16: lectura activa de Inventory

Artefactos locales:

- `pdd-backend-0.20.16.zip`
- `pdd-backend-0.20.16.zip.sha256`
- SHA256: `dba5f92df354eef2fceff3b843e471264e4de16351564e209bf993832c5e92a7`

El ZIP contiene el backend, contratos, tests y herramientas. No contiene
archivos `.env` con credenciales. El empaquetador convierte los scripts `.sh`
a finales de línea Unix. El procedimiento instalado
`tools/deploy_backend.sh` valida checksum, versión, suite pytest, SQL y
contrato operativo en `stage`; conserva un backup del backend anterior en
`promote` y publica los dos deployments de cada ambiente en `deploy`.

## TEST

Copiar ambos artefactos a `/tmp` del servidor TEST. Ejecutar allí:

```bash
cd /tmp
sha256sum -c pdd-backend-0.20.16.zip.sha256
unzip -p pdd-backend-0.20.16.zip tools/deploy_backend.sh > pdd-deploy-0.20.16.sh
bash -n pdd-deploy-0.20.16.sh
sudo bash /tmp/pdd-deploy-0.20.16.sh TEST 0.20.16 stage
sudo bash /tmp/pdd-deploy-0.20.16.sh TEST 0.20.16 promote
sudo bash /tmp/pdd-deploy-0.20.16.sh TEST 0.20.16 deploy
sudo bash /tmp/pdd-deploy-0.20.16.sh TEST 0.20.16 status
```

Confirmar que `stage` informe
`INVENTORY_EXCLUSION_LIMIT effective=1000 expected=1000`. Ejecutar el
deployment `PDD_INVENTORY_COVERAGE_PRECHECK` y validar el resultado. El
procedimiento operativo de 0.20.15 requiere además una corrida del master
`PDD_OPERATIONAL_DAILY_MASTER` en TEST antes de promover PROD.

## PROD

Después de validar TEST, copiar los **mismos** dos artefactos a `/tmp` de PROD.
Ejecutar allí como `root`, fuera de una corrida activa del diario:

```bash
cd /tmp
sha256sum -c pdd-backend-0.20.16.zip.sha256
unzip -p pdd-backend-0.20.16.zip tools/deploy_backend.sh > pdd-deploy-0.20.16.sh
bash -n pdd-deploy-0.20.16.sh
bash /tmp/pdd-deploy-0.20.16.sh PROD 0.20.16 stage
bash /tmp/pdd-deploy-0.20.16.sh PROD 0.20.16 promote
bash /tmp/pdd-deploy-0.20.16.sh PROD 0.20.16 deploy
bash /tmp/pdd-deploy-0.20.16.sh PROD 0.20.16 status
```

Ejecutar el precheck PROD y verificar `WARNING_CONTINUE` cuando haya entre 1 y
1000 pares incompletos. La foto de solo lectura del 28/12 sobre el último scope
aprobado encontró cero pares ambiguos y tres sin `product_site` activo:
10618/37, 10618/48 y 31472/48. Repetir el control SQL en el momento del
despliegue: el scope y los datos de Inventory pueden haber cambiado.

El script de despliegue no lanza corridas de negocio. La verificación posterior
del master PROD debe revisar el resumen `excluded_inventory_pairs`, la deuda
publicada y el estado del backlog.

## Resultado del despliegue del 28/12/2026

- TEST: `STAGED_OK`, `PROMOTED_OK` y `DEPLOYED_OK` con 0.20.16. Respaldo:
  `/srv/PDD/backend.prev-20261228-113323`. Worker activo y ambos deployments
  inspeccionados. El precheck manual `282adad4-1cd3-4658-950c-af3e53d6c9a0`
  terminó `READY`, con 36.240/36.240 pares cubiertos y cero faltantes.
- El master TEST `328f8c17-7fba-494e-8ba5-6e1a562945d6` terminó `Completed`
  con `NO_NEW_CLOSED_DATE`: la fecha 27/12 ya estaba procesada. No recalculó
  `DAILY_DECAS` con la versión nueva. El precheck ejecuta el lector corregido.
- PROD: el mismo ZIP pasó SHA256 y produjo `STAGED_OK`, `PROMOTED_OK` y
  `DEPLOYED_OK`. Respaldo:
  `/srv/PDD/backend.prev-20261228-114531`. Worker activo y ambos deployments
  inspeccionados. El precheck manual `afc855bf-072f-450d-953e-1debee223b47`
  terminó `WARNING_CONTINUE`: 36.237/36.240 cubiertos, tres
  `PRODUCT_SITE_MISSING`, límite 1000 y cero necesidades dirigidas afectadas.
- El master PROD conserva el schedule activo `0 21 * * *` en
  `America/Argentina/Buenos_Aires`, cola `pdd`. Una consulta `READ ONLY` tras
  el despliegue mostró backlog del 21/12 con 11.645 líneas y última corrida
  `DAILY_DECAS`/`PUBLISH` exitosa del 21/12.
- La revisión automática rechazó lanzar manualmente el master PROD porque
  puede modificar cálculos y backlog y el pedido autorizaba el despliegue.
  No se ejecutó esa corrida. El próximo schedule será la primera verificación
  del cálculo completo con 0.20.16, salvo autorización explícita para
  adelantarlo.
