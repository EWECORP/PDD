# Traspaso para el lunes 07/12: puente CONNEXA PROD → SGM PROD

**Corte:** sábado 05/12/2026, 18:55 ART. **Próximo objetivo:** vista previa de una línea real de un viaje confeccionado manualmente en CONNEXA PROD; después, decidir la primera publicación supervisada. **No hubo escrituras desde CONNEXA PROD al cierre de este documento.**

## Estado comprobado

| Componente | Estado y evidencia |
| --- | --- |
| Hotfix en worker DMZ Windows | Instalado `native-article-scope-unit-20261205-r5` en `E:\ETL\ETL_DIARCO\PDD\backend`. ZIP SHA256 `20D4531EC4ABB7FBAB86191399A6F97D5FFABF82DD0B10E1814391F0C204415C`. Backup del instalador: `E:\ETL\ETL_DIARCO\PDD\sgm-bridge-r5-backup-20261205-183717980`. |
| Origen y destino | Preflight de solo lectura `PREFLIGHT_OK`: origen `PROD`, PostgreSQL `186.158.182.127/connexa_platform_ms`; DMZ `10.54.200.92/data-sync`; linked server `DIARCOP001` con `data_source=192.168.0.11`, base remota `DiarcoP`; `rpc_out=1`, permisos, procedimientos y vista VK verificados. Driver `ODBC Driver 17 for SQL Server`. |
| Configuración privada del worker | `E:\ETL\ETL_DIARCO\PDD\backend\.env.sgm-bridge-prod`, con credenciales reales. `PDD_BRIDGE_ENABLE_WRITES=false`. `PDD_BRIDGE_TRUST_SERVER_CERTIFICATE=yes` porque la CA del certificado SQL no es confiable para ese cliente; el código conserva `Encrypt=yes`. Instalar un certificado/CA confiable y volver a `no` como solución permanente. No copiar credenciales al repositorio ni a tickets. |
| Proveedores piloto | `619` Prifamon, `33716` Distribuidora H&G, `14338` Pet's Class, `35060` RIZO SA y `7668` Sol Minerales. `PDD_BRIDGE_SUPPLIER_LIMIT=5`, `PDD_BRIDGE_ALLOW_ALL_SUPPLIERS=false`, `PDD_BRIDGE_ALLOW_BATCH_PROD=false`. La selección usa el código de proveedor de la **línea aprobada del viaje**. |
| Prefect PROD | Deployment `PDD_SGM_BRIDGE_PROD_MANUAL`, ID `efdb07b6-0b4a-43af-96e8-ef4d62c52217`, pool `dmz-diarco`, cola `default`, estado `READY`, sin schedules, `execute=False` por defecto. Su `PDD_BRIDGE_ENV_PATH` apunta al archivo PROD y las cinco identidades `PDD_BRIDGE_DEPLOYMENT_*` fijan PROD→PROD y los tres hosts. |
| Prefect TEST→PROD histórico | Deployment `PDD_SGM_BRIDGE_TEST_TO_PROD_MANUAL`, ID `909805fe-1c37-47c3-8fc1-0ae5cff52382`, **eliminado** en la consola CLI el 05/12. El runtime r5 también bloquea cualquier escritura entre ambientes distintos. |
| Primera vista previa PROD | Flow run `8e9b9bd7-ebcd-43ce-bd46-a523d17d5de2` (`steadfast-stoat`), `Completed`: `Puente PREVIEW ... ambiente=PROD, importaciones=VALKIMIA, lineas=0, incidencias=0`. Es lo esperado: el usuario confirmó que todavía no se confeccionó ningún viaje con líneas en CONNEXA PROD. El conteo de importaciones `VALKIMIA/PENDING` en `connexa_platform_ms` dio `0`. |

El preflight primero falló por los marcadores de usuario/contraseña de la plantilla y, tras completar credenciales PROD, por la cadena de certificado SQL. Se corrigió solo el `.env` privado del worker; el preflight final aprobó. La vista previa no abre SGM, por lo que la evidencia de la ruta remota es el preflight, además de los controles que el runtime ejecuta antes de un alta.

## Qué falta para el piloto real

1. El equipo de CONNEXA debe confeccionar **en PROD** un plan y viaje con líneas de uno de los cinco proveedores, aprobarlos y generar la importación `VALKIMIA` mediante el proceso de la aplicación. No crear filas manualmente por SQL. El puente **no** genera viajes ni importaciones.
2. La línea elegible debe tener `pdd_valkimia_import.status='PENDING'`, referencias externas nulas, plan `APPROVED` o `PARTIALLY_PUBLISHED`, viaje `APPROVED` o `PUBLISH_PENDING` y línea `RESERVED` o `PUBLISH_PENDING` con cantidades coherentes. El puente exige CD 41, `uom='UNIT'`, factor bulto entero válido y coincidencia entre sucursal de línea y parada. [Consulta de candidatos PROD de solo lectura](../backend/contracts/sql/sgm_bridge_pilot_candidate_prod_readonly.sql).
3. **Bloqueo de continuidad:** `pdd_backend/jobs/backlog.py` aún detiene `PDD_OPERATIONAL_DAILY_MASTER_PROD` cuando existe cualquier importación Valkimia `PENDING`, `ACCEPTED` o `PARTIAL`, y su proyección actual no descuenta cantidades comprometidas. Una importación real puede cortar el cálculo nocturno. Implementar y probar reservas/conciliación por línea antes de dejar viajes activos durante la operación continua; no quitar simplemente la barrera.
4. **Competencia SGM/VKM:** el SP nativo sincroniza por artículo, no por `U_ID_SINCRO`. VKM aceptó supervisar y resolver registros competidores identificados con usuario `CONNEXA`; esto no elimina la carrera entre el control previo y el SP. Confirmar operador, monitoreo y procedimiento de contingencia antes de activar el gate manual.
5. Confirmar que el publicador API/outbox no pueda emitir la misma línea y que los retornos legacy ignoren filas sin las referencias Connexa. Los canarios TEST→PROD validaron alta en `IntNecIN` y conversión a bultos con factores 1 y 6; **no** validaron preparación, `IntSalOUT`, remito ni entrega.

## Retomar desde otra terminal el lunes

Ejecutar cada comando PowerShell **en una línea**, desde el worker DMZ Windows. No se necesita activar el entorno virtual.

```powershell
Set-Location 'E:\ETL\ETL_DIARCO\PDD\backend'
```

```powershell
$env:PREFECT_API_URL = 'https://orquestador.connexa-cloud.com/api'
```

```powershell
$env:PDD_BRIDGE_ENV_PATH = 'E:\ETL\ETL_DIARCO\PDD\backend\.env.sgm-bridge-prod'
```

```powershell
& 'E:\ETL\ETL_DIARCO\venv\Scripts\python.exe' 'E:\ETL\ETL_DIARCO\PDD\backend\tools\sgm_bridge_preflight_runtime.py'
```

Exigir `PREFLIGHT_OK` y `origen=PROD destino=PROD pg=connexa_platform_ms base=data-sync sgm=192.168.0.11`. Si no coincide, no continuar. Comprobar el deployment:

```powershell
& 'E:\ETL\ETL_DIARCO\venv\Scripts\prefect.exe' deployment inspect 'PDD - Puente controlado Connexa SGM Valkimia/PDD_SGM_BRIDGE_PROD_MANUAL'
```

Una vez creado el viaje/importación en la aplicación, ejecutar la [consulta PROD de candidatos](../backend/contracts/sql/sgm_bridge_pilot_candidate_prod_readonly.sql) en `connexa_platform_ms`. La primera consulta muestra conteos; la segunda devuelve `trip_uuid`, `line_uuid`, proveedor, artículo y cantidades de candidatos al filtro SQL. La vista previa aplica controles adicionales. Si no devuelve filas, revisar los estados de aprobación/importación y el proveedor; `Completed` con `lineas=0` no prueba un envío.

Pegar un `trip_uuid` y un `line_uuid` de **la misma fila** de esa consulta:

```powershell
$trip = 'PEGAR_UUID_VIAJE_PROD'
```

```powershell
$line = 'PEGAR_UUID_LINEA_IMPORTACION_PROD'
```

```powershell
& 'E:\ETL\ETL_DIARCO\venv\Scripts\prefect.exe' deployment run 'PDD - Puente controlado Connexa SGM Valkimia/PDD_SGM_BRIDGE_PROD_MANUAL' --param "trip_uuid=$trip" --param "line_uuid=$line" --param max_lines=1 --param execute=false --watch
```

Consultar los logs con el UUID de flow run que devuelva el comando:

```powershell
& 'E:\ETL\ETL_DIARCO\venv\Scripts\prefect.exe' flow-run logs UUID_DE_LA_CORRIDA
```

Esperar `ambiente=PROD`, `lineas=1`, `incidencias=0`; inspeccionar también el resultado de la línea (`articulo`, proveedor, sucursal, cantidad, `q_bultos`, `q_factor`) antes de activar escritura.

## Activación y seguimiento, solo tras cerrar los puntos pendientes

- En el `.env.sgm-bridge-prod` real, los gates `PDD_BRIDGE_SGM_CALL_CONFIRMED`, `PDD_BRIDGE_NATIVE_VK_CONFIRMED`, `PDD_BRIDGE_QUANTITY_MAPPING_CONFIRMED`, `PDD_BRIDGE_API_PUBLISHER_DISABLED` y `PDD_BRIDGE_LEGACY_RETURNS_CONFIRMED` se ponen en `true` únicamente con evidencia del ambiente. Para competencia, confirmar **uno** entre `PDD_BRIDGE_SGM_ENTRY_DISABLED` y `PDD_BRIDGE_VKM_MANUAL_CONFLICT_HANDLING_CONFIRMED`. Cambiar `PDD_BRIDGE_ENABLE_WRITES=true` al final. Mantener `PDD_BRIDGE_ALLOW_BATCH_PROD=false`, `PDD_BRIDGE_ALLOW_UNSCOPED_PROD=false` y el schedule PROD inactivo.
- El primer `execute=true` debe especificar `trip_uuid`, `line_uuid` y `max_lines=1`. Si Prefect marca `Failed` o el ledger queda en `UNKNOWN`/`*_CALLING`, **no repetir el alta**: consultar `repl.PDD_BRIDGE_LINE`, `DiarcoP.dbo.T058_ARTICULOS_TRANSF_PEND` e `IntNecIN` y ejecutar conciliación explícita (`reconcile_only=true`, `execute=false`, mismo `line_uuid`) según el [procedimiento del canario](27_puente_prefect_controlado_connexa_sgm_valkimia_20261130.md).
- Tras un alta confirmada, comprobar `U_ID_SINCRO`, `INIId`, `M_ENVIADO='S'`, usuario `CONNEXA`, ausencia de duplicados y `Q_BULTOS × Q_FACTOR = INICnt1 = imported_quantity`. Vigilar `PDD_OPERATIONAL_DAILY_MASTER_PROD` y el estado de importación antes del siguiente cálculo nocturno.

## Archivos de referencia

- [Plan y riesgos del piloto](29_piloto_proveedores_puente_sgm_prod_20261205.md).
- [YAML de deployments DMZ](../backend/prefect.dmz-bridge.yaml); [plantilla de configuración PROD](../backend/.env.sgm-bridge-prod.example).
- [ZIP r5](../pdd-sgm-bridge-hotfix-r5.zip) y [checksum](../pdd-sgm-bridge-hotfix-r5.zip.sha256).
- [Diseño de integración y conciliación](21_integracion_connexa_sgm_valkimia_intnecin_intsalout_20261119.md).

**Seguridad de los archivos:** los `.env.sgm-bridge-prod` reales están excluidos por `.gitignore`; solo la plantilla sin credenciales y este traspaso deben compartirse. La carpeta de backup del instalador permanece en el worker, no en el repositorio.

**Otra estación de trabajo:** este documento y la consulta SQL están guardados en el árbol local de `PDD`, pero aún no forman parte de un commit. Para verlos desde otra estación, sincronizar los cambios del proyecto mediante el mecanismo habitual; no copiar el `.env` privado ni sus credenciales al repositorio. Desde otra terminal sobre esta misma carpeta ya están disponibles.
