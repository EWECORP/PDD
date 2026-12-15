# Despliegue controlado PDD por sucursal

Estado al 13/12/2026: **preparado, sin corte operativo**. Las sucursales 38
(Martínez) y 5 (San Martín) están `PREPARED` en
`stock_management.pdd_branch_rollout` de CONNEXA PROD. Ninguna está `ACTIVE`.
La elección entre 18 (Pergamino) y 10 (Junín) sigue pendiente para el lunes
14/12; no se incorporó ninguna de las dos al registro.

## Regla de fuente única

La habilitación es independiente por sucursal. Para una sucursal `ACTIVE`,
las **nuevas** transferencias de CD 41 se planifican, aprueban y publican
desde CONNEXA. Compras no puede dar de alta transferencias para esa sucursal
desde SGM. Las consultas y el seguimiento de transferencias históricas en
SGM/VKM siguen disponibles.

El responsable operativo cerrará o desestimará los registros previos de la
sucursal en SGM/VKM antes de activar CONNEXA. Registrar por artículo,
`U_ID_SINCRO` e `INIId` qué saldo se completó, canceló o se encuentra
remitido. Una fila `M_ENVIADO='S'` en T058 significa enviada a VKM, no
necesariamente deuda abierta. `REM` (remitida) y `ETR` (descartada por VKM)
son terminales aunque los contadores no sumen exactamente la cantidad
solicitada. No se debe borrar un remito real para volver a planificarlo.
Conservar respaldo y auditoría de los registros históricos. El puente exige
cero T058 con `M_ENVIADO='N'` y cero necesidades legacy VKM en `ACO` o `PRE`
con cantidad pendiente positiva en la sucursal antes de publicar. Un estado
VKM desconocido también detiene el corte hasta aclarar su significado.

## Secuencia por sucursal

1. Bloquear en SGM el alta de **nuevas** transferencias con destino a la
   sucursal y verificar con un usuario comprador que el bloqueo funciona.
   Registrar hora real y ticket. No bloquear el resto de funciones de SGM.
2. Cerrar o desestimar los registros previos mediante el procedimiento
   operativo SGM/VKM. Ejecutar
   [control remoto](../backend/contracts/sql/pdd_branch_cutover_data_sync_readonly.sql)
   en `data-sync`; las dos últimas consultas deben estar vacías. Registrar
   hora y evidencia del control. El SQL solo consulta: no elimina datos.
3. Ejecutar el cálculo diario y comprobar que el backlog PDD tiene una foto
   posterior al corte. Si quedó `DEGRADED`, la foto anterior sigue vigente:
   no aprobar planes nuevos hasta recuperar la publicación del backlog.
   Repetir el [cruce PDD](../backend/contracts/sql/pdd_pilot_branch_compare_pg_readonly.sql)
   con [SGM/VKM](../backend/contracts/sql/pdd_pilot_branch_compare_data_sync_readonly.sql)
   por sucursal y artículo en una ventana comparable. Revisar diferencias
   antes de aceptar cantidades a planificar.
4. Registrar la sucursal como `ACTIVE` con la
   [plantilla de activación](../backend/contracts/sql/pdd_branch_rollout_activate_template.sql),
   incluyendo las dos horas reales, tickets y responsable. La plantilla
   termina en `ROLLBACK`; revisar el resultado y cambiarlo a `COMMIT` solo
   para el corte decidido. Activar 38 y 5 por separado.
5. Crear y aprobar el plan en CONNEXA. Verificar que todos sus viajes,
   paradas y líneas pertenecen a sucursales activas; no combinar sucursales
   fuera del piloto en un viaje. Si existe más de un viaje para un plan,
   usar además su `trip_code` visible.
6. Desplegar la versión nueva del puente en el worker **existente**
   `dmz-diarco`, con su `.env.sgm-bridge-prod` y el deployment
   `PDD_SGM_BRIDGE_PROD_MANUAL`. Ejecutar primero `execute=false`; revisar
   todas las líneas, cantidades, proveedor, sucursal e incidencias. Ejecutar
   `execute=true` solo con el viaje completo y los controles operativos
   satisfechos. El marcador esperado en la corrida es
   `branch-plan-code-20261215-r9`.
7. Conciliar el viaje completo: cada línea debe tener los identificadores
   SGM y VKM, el ledger DMZ debe estar confirmado y el viaje debe figurar
   `PUBLISHED`. Una corrida fallida o un ledger `UNKNOWN` exige diagnóstico
   y conciliación antes de reintentar. No repetir el alta a ciegas.

Ejemplo PowerShell en `E:\ETL\ETL_DIARCO\PDD\backend` del servidor DMZ,
reemplazando el código por el plan real:

```powershell
$env:PREFECT_API_URL = 'https://orquestador.connexa-cloud.com/api'
& 'E:\ETL\ETL_DIARCO\venv\Scripts\prefect.exe' deployment run 'PDD - Puente controlado Connexa SGM Valkimia/PDD_SGM_BRIDGE_PROD_MANUAL' --param plan_code=PD-2026-12-10-6114 --param execute=false --watch
```

Si el plan tiene varios viajes, agregar `--param trip_code=<codigo-visible>`.
Para publicar se sustituye `--param execute=false` por
`--param execute=true` después de revisar la vista previa. El `plan_code`
del ejemplo es ilustrativo y no autoriza enviarlo.

En el `.env.sgm-bridge-prod`, `PDD_BRIDGE_ALLOWED_BRANCH_IDS=38,5` limita el
worker a las dos primeras sucursales; el registro `ACTIVE` aplica el segundo
control. `PDD_BRIDGE_SGM_ENTRY_DISABLED` representa un bloqueo global de
altas SGM y no debe declararse verdadero si solo se bloquearon 38 y 5.
El permiso alternativo
`PDD_BRIDGE_VKM_MANUAL_CONFLICT_HANDLING_CONFIRMED=true` requiere un
procedimiento real y un operador disponible para resolver artículos
competidores de otras sucursales. El resto de los gates de escritura
(`ENABLE_WRITES`, `ALLOW_TRIP_PACKAGE_PROD`, llamada SGM, ruta VKM,
cantidades, exclusión del otro publicador y retornos legacy) deben
validarse según el `.env` antes de ejecutar. La plantilla los deja
apagados por defecto.

## Contrato requerido al equipo BACK

El servicio Java de planificación debe consultar
`stock_management.pdd_branch_rollout` en la misma transacción de las
operaciones que modifican el plan. `PREPARED`, `PAUSED`, `RETIRED` o una fila
ausente impiden crear líneas planificadas para la sucursal y también aprobar
o publicar viajes pendientes. Una pausa no debe ocultar ni borrar planes
existentes. El backend debe rechazar cualquier viaje mixto que contenga
una sucursal no activa, incluso si otra sí está activa. Devolver un error
de negocio identificando la sucursal y el estado; no tratarlo como error
transitorio.

La cuenta técnica de BACK y la del worker DMZ necesitan `SELECT` sobre la
tabla; solo el rol operador del corte debe poder actualizar su estado y sus
evidencias. Verificar esos permisos con las identidades reales antes del
despliegue: la creación de la tabla no confirma los grants de otras cuentas.

Antes de aprobar, comprobar que el `backlogSnapshotVersion` del plan coincide
con la foto vigente y que su fecha de negocio es la última publicación
exitosa exigida para el piloto. Una corrida `DEGRADED` no renueva esa foto.
Mantener la validación de `rowVersion`, cantidades disponibles, UxB y
reservas existente. Revalidar la sucursal y la foto en publicación para
evitar que un plan aprobado antes de una pausa salga después.

El servicio SGM o su control de permisos debe impedir **solo el alta** de
transferencias con destino a sucursales activas en CONNEXA. La tabla PDD no
aplica por sí sola ese bloqueo en SGM; esa implementación y su prueba de
usuario deben quedar confirmadas en el ticket de corte. El equipo BACK
debe exponer el `planCode` y los `tripCode` en la UI para operar Prefect sin
buscar UUID en la base. La API/outbox publicadora alternativa debe continuar
apagada mientras el puente Prefect sea el único publicador de `VALKIMIA`.

## Cálculo diario y contingencia

El cambio del pipeline mantiene `DAILY_DECAS` calculado cuando hay
importaciones activas que impiden reemplazar el backlog. En ese caso el
resultado lógico es `DEGRADED`, la foto anterior se conserva y Prefect emite
`pdd.backlog.held_active_imports`. Operaciones debe revisar el evento y
resolver los imports activos; luego reejecutar la publicación pendiente o
el pipeline diario y confirmar nueva fecha de backlog. **No interpretar
el estado técnico `Completed` de Prefect como backlog actualizado**: leer
el `status` del resultado y la fecha de foto.

Para detener el piloto de una sucursal, pausar primero nuevas aprobaciones
y corridas Prefect; esperar que termine cualquier viaje ya iniciado. Usar
la [plantilla de pausa](../backend/contracts/sql/pdd_branch_rollout_pause_template.sql)
para pasarla a `PAUSED`. Conciliar ledger, T058, VKM y referencias de
CONNEXA. Si un plan todavía no generó efectos remotos, cancelarlo por el
flujo de negocio y verificar liberación de reservas. Si alguna línea llegó
a SGM/VKM, resolverla por identidad y estado con los operadores de ambos
sistemas; cancelar el plan en CONNEXA solo después de establecer qué deuda
quedó vigente. No ejecutar borrados masivos ni habilitar de inmediato el
alta SGM: el retorno a SGM requiere cierre del viaje, conciliación de saldo
y nuevo corte registrado. La reactivación exige evidencia reciente de
bloqueo SGM y limpieza remota.

## Límite del puente temporal

El SP nativo `SD03_GERENCIA_SINCRO_IDA_VK` de SGM selecciona pendientes por
**artículo**, no por sucursal ni `U_ID_SINCRO`. El puente comprueba que
existe un único pendiente del artículo inmediatamente antes de invocarlo,
pero puede aparecer otro pendiente en una sucursal fuera del piloto entre
el control y la llamada. Para el piloto, supervisar el artículo durante
cada ejecución y contar con el procedimiento manual de resolución de
colisiones. Para ampliar el despliegue, se necesita un SP remoto que aísle
la transferencia por identidad o una pausa operacional de altas SGM en
todo el alcance de artículos que se publican. El registro de sucursales no
elimina por sí mismo esta carrera.

La [comparación inicial](33_comparacion_pdd_sgm_sucursales_20261213.md)
se hizo con foto PDD del 10/12 y altas SGM posteriores. Sirve como
inventario preliminar; no es una conciliación final ni valida cantidades
para publicar.
