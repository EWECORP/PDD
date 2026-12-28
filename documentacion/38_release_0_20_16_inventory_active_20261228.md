# Release PDD 0.20.16: lectura activa de Inventory

Artefactos locales:

- `pdd-backend-0.20.16.zip`
- `pdd-backend-0.20.16.zip.sha256`
- SHA256: `dd9b1cb032bb8857b0a409cb06b9eeb7a9f2f5e12cbd0ef2b70364bfc2ce4ba3`

El ZIP contiene el backend, contratos, tests y herramientas. No contiene
archivos `.env` con credenciales. El procedimiento instalado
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
