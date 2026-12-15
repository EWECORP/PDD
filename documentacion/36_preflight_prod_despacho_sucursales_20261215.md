# Preflight PROD para despachos controlados por sucursal

Revisión de solo lectura del 15/12/2026 (ART). Alcance inicial: sucursal 5
San Martín y sucursal 38 Martínez. **Resultado actual: no habilitar aún el
primer envío desde CONNEXA.** Los saldos remotos cambian durante la jornada;
los valores siguientes son una foto, no un certificado de corte.

## Estado comprobado

| Control | Sucursal 5 | Sucursal 38 |
|---|---:|---:|
| `pdd_branch_rollout` en CONNEXA PROD | `PREPARED` | `PREPARED` |
| Backlog PROD, fecha de negocio | 14/12 | 14/12 |
| Líneas PDD / unidades disponibles | 233 / 15.447 | 309 / 15.696 |
| Líneas PDD `INCOMPLETE` | 4 | 5 |
| T058 enviadas a VKM, segunda lectura | 45 / 5.930 unidades | 74 / 10.896 unidades |
| T058 `M_ENVIADO='N'` | 0 | 0 |
| VKM `ACO` abierta, fuente `IntNecIN` | 45 / 5.930 unidades | 74 / 10.896 unidades |
| VKM `REM` con saldo sin remitir | 16 / 3.054 unidades | 9 / 2.957 unidades |
| VKM `PRE` con saldo sin remitir | 0 | 0 |
| **Saldo VKM legacy que exige conciliación** | **8.984 unidades** | **13.853 unidades** |

Entre dos consultas de esta revisión, T058/VKM pasó de 44 a 45 filas en
la sucursal 5 y de 72 a 74 en la 38. La cantidad ACO aumentó 648 y 653
unidades respectivamente. Esto demuestra que aún hubo altas legacy
concurrentes; el corte de altas SGM todavía no puede darse por probado.

Las filas `REM` pueden contener unidades realmente remitidas y saldo
pendiente. Resolver el saldo con Operaciones/VKM por `INIId` y
`U_ID_SINCRO`; conservar la trazabilidad de lo ya remitido. No borrar
histórico de T058 o remitos como sustituto de la conciliación.

En CONNEXA PROD no hay importaciones activas CD 41 ni planes con líneas
de 5/38. `PDD_OPERATIONAL_DAILY_MASTER_PROD` terminó correctamente para
el 14/12, y la foto de backlog actual está publicada. Es anterior al
corte remoto que todavía debe efectuarse.

La tabla de rollout es propiedad de `connexa_platform_user` y no tiene
grants explícitos. Comprobar `SELECT` con las cuentas reales de BACK y del
worker DMZ si son distintas del propietario.

## Infraestructura y versión

El deployment `PDD_SGM_BRIDGE_PROD_MANUAL` existe en el pool ya vigente
`dmz-diarco`, cola `default`, sin schedule y con `execute=false` por defecto.
Una vista previa de solo lectura del 15/12 sobre un plan cancelado terminó
`Completed` y confirmó que el worker ejecuta
`branch-plan-code-20261213-r7`. El paquete cancelado quedó `BLOCKED`
antes de cualquier alta. Los SP de publicación y retorno en `data-sync`
siguen instalados y ejecutables para el login de consulta; los linked
servers SGM y VKM tienen acceso de datos y RPC saliente habilitados.

La versión local `branch-plan-code-20261215-r8` añade al preflight la deuda
`PRE` y consulta la fuente `IntNecIN` mediante el linked server, para no
depender de una vista que puede omitir deuda histórica. Pasó los tests
locales. **Falta copiar**
`backend/pdd_backend/jobs/sgm_bridge.py` actualizado al worker DMZ y
confirmar el marcador `r8` con otra vista previa antes de `execute=true`.
El [SQL de corte](../backend/contracts/sql/pdd_branch_cutover_data_sync_readonly.sql)
también quedó actualizado para usar `IntNecIN` y `ACO/PRE/REM`.

Hay una fila `UNKNOWN` antigua en el ledger PROD, asociada a la importación
`08c92e48-1ef6-4a49-b9e5-4718ceefc18f` del incidente de sucursal 10.
No pertenece a los nuevos viajes de 5/38; conservarla identificada y no
reintentarla automáticamente.

## Orden mínimo para el primer viaje real

1. Seleccionar **una sucursal** para empezar. Bloquear altas nuevas en SGM
   solo para esa sucursal y probar el bloqueo con un usuario comprador.
   Registrar hora y ticket. Mantener consultas y operaciones históricas.
2. Conciliar sus ACO, PRE y REM con saldo. Repetir el SQL de corte hasta
   obtener cero T058 `N` y cero deuda legacy sin remitir. Registrar el
   resultado y su hora **después** del bloqueo SGM. Repetir la comprobación
   justo antes del primer envío: los saldos cambiaron durante esta revisión.
3. Actualizar o validar el cálculo PDD tras el corte y comparar deuda por
   sucursal/artículo con SGM/VKM. Revisar las 4 líneas `INCOMPLETE` de 5
   y las 5 de 38 (`PACKAGES_PER_PALLET_MISSING`); corregir datos de empaque
   o excluir esos artículos del primer viaje.
4. Activar solo esa sucursal con la
   [plantilla transaccional](../backend/contracts/sql/pdd_branch_rollout_activate_template.sql)
   y evidencias reales. Comprobar que BACK aplica `ACTIVE` al crear,
   aprobar y publicar, y que el publicador API/outbox alternativo no envía
   las mismas importaciones.
5. Confirmar en el DMZ `.env.sgm-bridge-prod`, permisos de lectura sobre
   rollout, preflight SQL/SGM, versión `r8`, y todos los gates de escritura.
   `PDD_BRIDGE_SGM_ENTRY_DISABLED` debe seguir `false` si el corte SGM es
   solo por sucursal; el procedimiento manual de colisiones por artículo
   debe estar realmente disponible antes de activar el gate alternativo.
6. Crear un **viaje de una sola línea** de un artículo sin otra T058 `N`
   del mismo artículo en ninguna sucursal. Previsualizar por `plan_code`,
   luego ejecutar una sola vez. Conciliar UUID de línea, `U_ID_SINCRO`,
   `INIId`, cantidad en unidades/bultos/factor, ledger `VK_OK` y estado del
   viaje. Si queda `UNKNOWN`, detener el piloto y conciliar; no reenviar.
7. Antes del siguiente cálculo diario, comprobar cómo la integración de
   retorno lleva la importación a estado terminal y actualiza deuda y
   reservas. El puente de publicación deja la cabecera `PENDING`; sin
   reconciliación real, el backlog nocturno no se renovará. El cambio local
   del pipeline a `DEGRADED` permite conservar `DAILY_DECAS`, pero deja
   backlog viejo. Verificar su despliegue en el worker PROD; no se pudo
   confirmar desde Prefect. Este punto impide extender el piloto de forma
   continua hasta que el retorno y la proyección de deuda estén probados.

El SP nativo `SD03_GERENCIA_SINCRO_IDA_VK` selecciona T058 por artículo,
sin acotar por sucursal o `U_ID_SINCRO`. El puente verifica que haya un único
pendiente justo antes de invocarlo, pero otra sucursal SGM puede crear uno
entre el control y la llamada. Supervisar cada artículo durante el canario;
para ampliar el despliegue se necesita aislamiento remoto por identidad o
una pausa operacional del alta SGM en el alcance de artículos publicados.

La sucursal 18 o 10 aún no aparece en `pdd_branch_rollout`; requiere decisión,
alta `PREPARED`, conciliación propia y activación posterior. Ninguna está
incluida en el primer corte.
