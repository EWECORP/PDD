# Envio de un viaje completo a SGM/Valkimia (r6)

## Estado de despliegue verificado el 06/12/2026

El operador instaló r6 en el worker DMZ Windows. El instalador devolvió `trip-package-20261206-r6` y creó el backup `E:\ETL\ETL_DIARCO\PDD\pdd-sgm-bridge-hotfix-r6-backup-20261206-100847278`. El preflight de solo lectura devolvió `PREFLIGHT_OK`: origen PROD en `connexa_platform_ms`, destino PROD vía `data-sync` y SGM `192.168.0.11`, proveedores ALL, permisos, procedimientos y vista VK correctos. Prefect actualizó el deployment manual `efdb07b6-0b4a-43af-96e8-ef4d62c52217`; `inspect` confirmó `status=READY`, `schedules=[]`, `execute=False`, `max_lines=1000`, pool `dmz-diarco`, las cinco identidades PROD y el directorio del worker DMZ.

El `parameter_openapi_schema` muestra `max_lines.default=1` porque refleja la firma de la función Python; el deployment aplica `parameters.max_lines=1000`. Todavía no hay evidencia de una vista previa r6 con un viaje real ni de una publicación PROD. El instalador no cambió el `.env` privado ni habilitó escrituras.

El viaje aprobado de CONNEXA PROD es la unidad operativa de publicacion. Una corrida manual requiere `trip_uuid` y toma **todas** las lineas de ese viaje, incluidas las ya confirmadas para comprobar el avance. En `execute=true` no se admite `line_uuid`. `max_lines=1000` es un tope de seguridad sobre el viaje completo: si lo supera, se bloquea antes de escribir; no divide el viaje en tandas.

## Controles previos al primer alta

El puente comprueba que todas las lineas tengan importacion VALKIMIA, parada y destino consistentes, cantidad y factor representables, aprobacion del viaje y plan, ausencia de pares articulo/sucursal repetidos y estado de publicacion coherente. Luego valida en SGM que cada articulo pendiente es UNIT y no tiene otra transferencia pendiente que pueda competir con la ruta nativa. Un `UNKNOWN` o `*_CALLING` en el ledger impide comenzar el paquete. Dos corridas del mismo viaje no pueden ejecutarse simultaneamente por el bloqueo del viaje en PostgreSQL.

La vista previa devuelve `trip_line_count`, `already_confirmed`, `selected`, `issues` y `package_status`. Si hay incidencias, la ejecucion se detiene antes de conectar con SGM. La ruta fijada por el deployment es CONNEXA PROD a SGM PROD. El deployment manual no tiene schedule.

## Ejecucion en el worker DMZ

Instalar `pdd-sgm-bridge-hotfix-r6.zip` y su `.sha256` con `tools/install_sgm_bridge_hotfix.ps1` en el backend del worker. El instalador verifica el hash y crea un backup; no modifica el `.env` real ni el deployment Prefect. Registrar el deployment actualizado con `prefect deploy --prefect-file prefect.dmz-bridge.yaml --all` desde `E:\ETL\ETL_DIARCO\PDD\backend`. Confirmar con `prefect deployment inspect` que `max_lines` es 1000, `execute` es false, las cinco identidades de ruta siguen en PROD y no hay schedules.

Con un viaje aprobado en CONNEXA PROD, usar una linea por comando PowerShell:

```powershell
$trip = 'PEGAR_UUID_VIAJE_PROD'
```

```powershell
& 'E:\ETL\ETL_DIARCO\venv\Scripts\prefect.exe' deployment run 'PDD - Puente controlado Connexa SGM Valkimia/PDD_SGM_BRIDGE_PROD_MANUAL' --param "trip_uuid=$trip" --param execute=false --watch
```

Consultar los logs y verificar `package_status=READY`, `issues=[]`, `trip_line_count` igual al numero esperado de lineas y `selected` igual a las pendientes. Revisar cantidades (`q_bultos * q_factor = quantity`) y destinos. Un `Completed` con cero lineas requiere comprobar que el viaje realmente este `PUBLISHED`.

La publicacion requiere los gates de ambiente ya establecidos, `PDD_BRIDGE_ENABLE_WRITES=true` y `PDD_BRIDGE_ALLOW_TRIP_PACKAGE_PROD=true` en el `.env.sgm-bridge-prod` **privado** del worker. El gate anterior `ALLOW_BATCH_PROD` no habilita envios en r6. `PDD_BRIDGE_ALLOW_UNSCOPED_PROD` permanece en false. Con todos los controles de produccion cerrados:

```powershell
& 'E:\ETL\ETL_DIARCO\venv\Scripts\prefect.exe' deployment run 'PDD - Puente controlado Connexa SGM Valkimia/PDD_SGM_BRIDGE_PROD_MANUAL' --param "trip_uuid=$trip" --param execute=true --watch
```

Consultar el resultado y la [consulta de avance](../backend/contracts/sql/sgm_bridge_trip_progress_prod_readonly.sql). `package_status=PUBLISHED` exige todas las lineas con IDs externos y viaje `PUBLISHED` en CONNEXA. Comprobar tambien `U_ID_SINCRO`, `INIId`, `M_ENVIADO='S'` y las filas de `IntNecIN` en SGM/VKM.

## Fallos y limite de atomicidad

SGM/Valkimia no ofrece una transaccion distribuida de todo el viaje. Las altas se hacen en secuencia: si falla la linea 8, las 7 anteriores pueden estar confirmadas. El proceso se detiene y conserva esas referencias; el estado del viaje queda parcial. **No repetir el alta del viaje a ciegas.** Conciliar primero la linea ambigua con `reconcile_only=true`, `execute=false`, `trip_uuid` y `line_uuid`; luego volver a la vista previa del viaje. Solo las pendientes confirmadas como no enviadas se retoman. Una modificacion del viaje entre la vista previa y la ejecucion obliga a repetir el preflight; no hay bloqueo de edicion de la aplicacion durante toda la corrida.

**Pendiente operativo:** el bridge deja `pdd_valkimia_import.status='PENDING'` incluso cuando todas las lineas se publicaron. El guard actual del backlog rechaza importaciones activas y puede detener `PDD_OPERATIONAL_DAILY_MASTER_PROD`. Antes de operar continuamente hay que conciliar esas importaciones/reservas con la deuda y comprobar el flujo diario. No cambiar el estado por SQL solo para sortear el guard.
