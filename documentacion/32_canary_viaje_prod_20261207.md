# Canary de viaje PDD en PROD — 07/12/2026

**Estado actual a las 15:35 ART:** canary publicado y verificado; tres necesidades anuladas manualmente en VKM (`ETR`); cierre CONNEXA aplicado y verificado. Importación, plan, viaje, parada y líneas `CANCELLED`; outbox `DEAD_LETTER`; reservas liberadas; cero importaciones activas CD 41. Falta comprobar la corrida diaria programada a las 21:00 ART.

## Estado observado

- Viaje `PV-2026-12-07-1933`, UUID `43e152b2-728f-436b-ac7d-9b13f27be27c`, plan `PD-2026-12-06-5822`.
- Operaciones aprobó usar la foto de deuda del 06/12. La consulta en `connexa_platform_ms` confirmó que plan, líneas y backlog vigente comparten `b8628c92-1aec-4db1-8da0-8470f07f9a4d`.
- Vista previa Prefect `9785f1e6-6134-4c6f-a94b-ad087cb8ac92`: r6 `trip-package-20261206-r6`, PROD, 3 líneas, 0 confirmadas, 3 pendientes, 0 incidencias, paquete `READY`. `Completed` corresponde solo a la vista previa.
- Parámetros de esa corrida confirmados por el operador: `execute=false`, `reconcile_only=false`, `max_lines=1000`, `line_uuid=null` y el `trip_uuid` del viaje. La consulta de solo lectura en `data-sync` devolvió las tres identidades esperadas con ledger, staging, SGM y Valkimia en `NULL`: no hay evidencia de alta por este puente.
- El intento `execute=true` `d6455d0d-6b70-40ab-9c1f-9de9d3b8a32a` falló a las 10:58 ART en `PDD_BRIDGE_ENABLE_WRITES=false`, antes de crear el motor PostgreSQL o conectar a data-sync. No produjo altas remotas ni ledger.
- El segundo intento `execute=true` `2755b6a5-b5ee-429c-89c5-2297b5b2a831` falló a las 11:03 ART en `PDD_BRIDGE_SGM_CALL_CONFIRMED=false`, también antes de crear el motor PostgreSQL o conectar a data-sync. `PDD_BRIDGE_ENABLE_WRITES` ya se leyó como habilitado. No produjo altas remotas ni ledger. Revisar todos los gates y su evidencia juntos antes de una nueva corrida.
- Revisión del `.env.sgm-bridge-prod` privado compartida por el operador: `ALLOW_TRIP_PACKAGE_PROD=true`, `ENABLE_WRITES=true`, pero `SGM_CALL_CONFIRMED=false`, `NATIVE_VK_CONFIRMED=false`, `SGM_ENTRY_DISABLED=false`, `VKM_MANUAL_CONFLICT_HANDLING_CONFIRMED=false`, `QUANTITY_MAPPING_CONFIRMED=false`, `API_PUBLISHER_DISABLED=false` y `LEGACY_RETURNS_CONFIRMED=false`. `ALLOW_UNSCOPED_PROD=false` y proveedores `ALL` con su gate están correctos. Volver a `ENABLE_WRITES=false` hasta cerrar los controles y la contingencia diaria; no relanzar para descubrir un gate por vez.
- Confirmación operativa del 07/12: el usuario informó que Prefect es el único publicador de estas líneas Valkimia y que VKM supervisará los conflictos durante el canary. Los canarios del 05/12 documentan el SP de alta SGM PROD, la ruta nativa a `IntNecIN`, la conversión con factores 1 y 6 y el filtro de retornos legacy; el preflight PROD del 06/12 confirmó ruta, firmas y permisos. Antes del retiro, la importación activa bloqueaba la continuidad del diario; el cierre de las 15:35 ART resolvió ese bloqueo.
- **Publicación ejecutada:** corrida Prefect `6456ee7e-eeb2-4477-bed8-2a6cb4cbcba4` a las 11:14–11:15 ART, `Puente EXECUTE version=trip-package-20261206-r6`, 3 pendientes, 0 incidencias. Los logs marcaron las tres líneas `VK_OK` y luego `Viaje ... publicado completo: 3/3 lineas confirmadas`; el flow terminó `Completed`. La conciliación externa posterior confirmó las tres altas; no repetir `execute=true`.
- El usuario confirmó posteriormente que el viaje llegó correctamente a Valkimia. Esta confirmación operativa se suma al log 3/3 y a las grillas de conciliación compartidas después.
- Conciliación de solo lectura inmediatamente posterior al alta: data-sync devolvió tres `ALTA_CONFIRMADA`, ledger `VK_OK`, staging `PROCESADO`, T058 `M_ENVIADO='S'`, los seis IDs de la tabla y `IntNecIN.INIEst='ACO'` para las tres necesidades. CONNEXA devolvió plan/viaje/líneas `PUBLISHED`, ambos IDs externos por línea y una importación CD 41 `PENDING`. Estos eran los estados antes de la anulación VKM y del cierre local.

| Artículo | Línea de importación | U_ID_SINCRO | INIId |
| ---: | --- | ---: | ---: |
| 2006 | `73c70488-a7e4-4e68-b1dd-503174bf076b` | 10368276 | 167286115 |
| 2231 | `951a91b7-70a5-41fc-9212-337f17926db4` | 10368273 | 167286114 |
| 2904 | `a27ff106-5de8-41e5-9bb8-8e6472049567` | 10368277 | 167286116 |
- La importación `dc0dd5ef-0973-495f-bdbf-5f1eb837758a` llegó a estar `PENDING`; después de la publicación, las tres líneas conservaron sus IDs externos. Tras el retiro figura `CANCELLED`.

| Artículo | Sucursal | Proveedor SGM | Unidades | Factor | Bultos |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 2006 | 3 | 1032 | 20 | 20 | 1 |
| 2231 | 3 | 1941 | 10 | 10 | 1 |
| 2904 | 3 | 6226 | 12 | 6 | 2 |

La [consulta de control](../backend/contracts/sql/sgm_bridge_canary_trip_20261207_readonly.sql) devuelve estos datos y el estado actual sin escribir.

## Continuidad del diario

`PDD_OPERATIONAL_DAILY_MASTER_PROD` está programado a las 21:00 ART. El publicador de backlog en `pdd_backend/jobs/backlog.py` rechaza importaciones `PENDING`, `ACCEPTED` o `PARTIAL`. Tras la publicación del canary, la importación quedó `PENDING` y activó ese guard. El retiro transaccional aplicado el 07/12 a las 15:35 ART eliminó ese bloqueo concreto: la comprobación posterior mostró cero importaciones activas CD 41. La ejecución real del diario de las 21:00 sigue pendiente.

No cambiar solamente el `status` para sortear el guard: `active_imported_quantity` aún se publica como cero y se podría volver a planificar deuda comprometida. El retiro del canary requiere anulación funcional en VKM y cierre transaccional de líneas, viaje, plan, outbox y reservas en CONNEXA, con las guardas del preflight. Verificar por consulta que ya no quede una importación activa antes de las 21:00 y vigilar el diario.

## Ejecución supervisada cuando se cierre la decisión

1. Confirmar en el worker DMZ la ruta PROD→PROD, el preflight remoto y que el publicador API/outbox del adapter Valkimia esté inactivo. Confirmar que los retornos legacy ignoren estas filas y que SGM no reciba altas competidoras, o que VKM supervise su resolución. En el `.env.sgm-bridge-prod` privado se requieren `PDD_BRIDGE_SGM_CALL_CONFIRMED=true`, `PDD_BRIDGE_NATIVE_VK_CONFIRMED=true`, `PDD_BRIDGE_QUANTITY_MAPPING_CONFIRMED=true`, `PDD_BRIDGE_API_PUBLISHER_DISABLED=true`, `PDD_BRIDGE_LEGACY_RETURNS_CONFIRMED=true`, uno entre `PDD_BRIDGE_SGM_ENTRY_DISABLED=true` y `PDD_BRIDGE_VKM_MANUAL_CONFLICT_HANDLING_CONFIRMED=true`, además de `PDD_BRIDGE_ALLOW_TRIP_PACKAGE_PROD=true`. Poner `PDD_BRIDGE_ENABLE_WRITES=true` al final, solo tras validar cada control. Mantener `PDD_BRIDGE_ALLOW_UNSCOPED_PROD=false`. El flow relee el archivo en cada corrida; no hace falta redesplegar Prefect. No exponer credenciales.
2. Repetir la vista previa del viaje si fue editado. Exigir 3 líneas, 0 incidencias, `package_status=READY`, sucursal 3 y las cantidades/factores de la tabla.
3. Ejecutar una sola corrida manual, sin `line_uuid`:

   ```powershell
   $trip = '43e152b2-728f-436b-ac7d-9b13f27be27c'
   & 'E:\ETL\ETL_DIARCO\venv\Scripts\prefect.exe' deployment run 'PDD - Puente controlado Connexa SGM Valkimia/PDD_SGM_BRIDGE_PROD_MANUAL' --param "trip_uuid=$trip" --param execute=true --watch
   ```

4. Exigir `package_status=PUBLISHED`, 3/3 líneas con referencias en CONNEXA y ejecutar la [conciliación de solo lectura en data-sync](../backend/contracts/sql/sgm_bridge_canary_trip_20261207_data_sync_readonly.sql). Debe devolver exactamente tres filas, todas con `verification='ALTA_CONFIRMADA'`, los tres pares `U_ID_SINCRO`–`INIId`, `M_ENVIADO='S'`, `IntNecIN` y cantidades 20, 10 y 12. La [consulta de avance en CONNEXA](../backend/contracts/sql/sgm_bridge_trip_progress_prod_readonly.sql) confirma el estado del viaje y las referencias externas.
5. Si una línea falla o queda `UNKNOWN`/`*_CALLING`, detener el paquete. Las líneas anteriores pueden estar publicadas. Conciliar por `trip_uuid` y `line_uuid` con `reconcile_only=true`, `execute=false`; después repetir la vista previa. No relanzar `execute=true` a ciegas.

El procedimiento técnico vigente y el límite de atomicidad están en [31_envio_paquete_viaje_sgm_prod_20261206.md](31_envio_paquete_viaje_sgm_prod_20261206.md).

## Retiro aplicado el 07/12

El usuario pidió cancelar el canary en Valkimia y cerrar lo pendiente en CONNEXA para que el cálculo diario continúe. Las tres necesidades fueron anuladas funcionalmente en VKM. La nueva lectura de data-sync muestra `INIEst='ETR'` y `INICnt1Rem=0` en los tres `INIId`. `INICnt1Pre` aparece igual a la cantidad completa (20, 10 y 12), por lo que la consulta conservadora marca `REVISAR_ESTADO`. El operador VKM confirmó expresamente que ese valor es una marca de cierre por anulación y que no hubo preparación física ni armado.

El [preflight de retiro de solo lectura en CONNEXA PROD](../backend/contracts/sql/sgm_bridge_canary_retirement_preflight_prod_readonly.sql), antes del cierre, devolvió una importación CD 41 `PENDING` de 3 líneas y 42 unidades; plan/viaje/líneas `PUBLISHED`; outbox `PENDING`, cero intentos y sin procesar; una parada `PLANNED`; un viaje para el plan y una importación para el viaje; cero eventos de ejecución, lote o despacho; cero asignaciones; cantidades locales aceptadas/preparadas/remitidas/canceladas en cero. Las reservas de backlog eran 20, 10 y 12 unidades (`active_imported_quantity=0`). El cierre liberó esas reservas, conservó los seis IDs externos y cerró el outbox.

Orden: anulación funcional de los tres `INIId` en VKM (hecha); comprobar `ETR`, remitido cero y semántica del preparado (hecho); ejecutar la [simulación transaccional en CONNEXA](../backend/contracts/sql/sgm_bridge_canary_retirement_prod_dry_run.sql), que termina en `ROLLBACK`; ejecutar el [mismo cierre con `COMMIT`](../backend/contracts/sql/sgm_bridge_canary_retirement_prod_apply.sql) solo si la simulación muestra las tres líneas esperadas y `active_imports_cd41=0`; repetir el preflight de solo lectura y verificar reservas en cero. No borrar `IntNecIN`, T058 ni el ledger, y no marcar solo la cabecera `COMPLETED` o `CANCELLED`.

**Ejecución y verificación:** se conectó directamente a `connexa_platform_ms` con las credenciales locales, sin mostrarlas. La primera simulación detectó que PROD no tiene la columna `normalized_status`; se corrigieron ambos scripts para usar `status_id`, confirmado por el esquema real. La segunda simulación devolvió `SIMULACION_OK` y tres filas `CANCELLED`, con reservas cero y `active_imports_cd41=0`, y terminó en `ROLLBACK`. Después se ejecutó el cierre con `COMMIT`; devolvió `CIERRE_OK`. Una consulta nueva de solo lectura confirmó importación, plan, viaje, parada y tres líneas `CANCELLED`; outbox `DEAD_LETTER`, sin intentos previos; cero eventos, lotes, despachos y asignaciones; tres reservas `active_planned_quantity=0`, `active_imported_quantity=0`; cero importaciones activas CD 41. Los seis IDs externos SGM/VKM permanecen en las líneas. La disponibilidad para planificar volvió a 180, 290 y 60 unidades. El cálculo diario de las 21:00 todavía no se ejecutó, por lo que su resultado final debe verificarse luego de esa hora.
