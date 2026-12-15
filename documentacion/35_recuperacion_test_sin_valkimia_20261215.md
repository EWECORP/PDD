# TEST sin VKM: recuperación del backlog y salida permanente

Fecha: 15/12/2026, horario ART. Ambiente afectado:
`connexa_platform_test`. No se modificaron SGM ni VKM PROD.

## Incidente y recuperación aplicada

El `PDD_OPERATIONAL_DAILY_MASTER` de TEST, corrida Prefect
`01a2681a-af4e-7491-85e5-110c9333a940`, confirmó `DAILY_DECAS` para
14/12 y falló al publicar backlog. La versión desplegada en el worker
`pdd-test-127` todavía lanza `RuntimeError` cuando existe una importación
`PENDING`, `ACCEPTED` o `PARTIAL`. El código local más nuevo devuelve
`DEGRADED` y conserva la foto anterior, pero tampoco concilia importaciones
activas en la deuda.

La única importación activa era
`b3a082bd-5fa0-463c-840e-bf62490777f1`, del plan visible
`PD-2026-12-10-6114` y viaje `PV-2026-12-11-6218`: 169 líneas,
5.662 unidades, sucursal 38. No había IDs externos en las líneas, ni
eventos de ejecución, lote o despacho. El outbox estaba `PENDING` con cero
intentos. Una consulta directa al ledger `repl.PDD_BRIDGE_LINE` de
`data-sync` devolvió cero filas para esta importación. No se observó
evidencia de envío remoto por el antiguo puente TEST→PROD.

Se simuló con `ROLLBACK` y después se aplicó en TEST el
[cierre transaccional específico](../backend/contracts/sql/pdd_test_no_vkm_retire_20261215.sql).
Quedaron `CANCELLED` el plan, viaje, parada, importación y sus 169 líneas;
el outbox pasó a `DEAD_LETTER` y las 5.662 unidades reservadas quedaron en
cero. La operación está registrada en `pdd_business_event_log`.

La revisión posterior detectó otras 1.245 líneas con
`active_planned_quantity > 0`, por 95.070 unidades, sin ningún plan
`APPROVED` o `PARTIALLY_PUBLISHED` que justificara la reserva. De ellas,
831 no tenían una línea de viaje asociada. En TEST solo quedaban dos planes
`CANCELLED`, dos `DRAFT` y uno `VALIDATED`. Se simuló y aplicó la
[liberación con guardas](../backend/contracts/sql/pdd_test_orphan_reservations_20261215.sql)
sin borrar planes ni necesidades. El plan `VALIDATED` se conserva, pero sus
versiones de línea de backlog cambiaron: debe refrescarse y revalidarse
antes de aprobarlo.

El backlog se publicó directamente en TEST desde la corrida `DAILY_DECAS`
`433b8f31-83b7-5568-a462-38b20ae4478f`, con actor
`pdd.recovery.test_no_vkm.20261215`. Nueva corrida de backlog:
`d91fe239-5ec8-4afa-be2f-05ab468b1bcd`; fecha de negocio 14/12,
11.196 líneas y 12.124 asignaciones de fuente. Una conexión nueva confirmó
`SUCCEEDED`, `is_current=true`, cero importaciones activas y cero reservas
activas en la foto vigente.

## Corrección de ruta Prefect

El deployment manual `PDD_PUBLISH_BACKLOG_TEST_MANUAL` seguía asignado en
Prefect a la cola `pdd`, tomada por un worker PROD, aunque el YAML local
indica `pdd-test-127`. Un intento de recuperación creó la corrida
`68b1e15b-83c6-428e-aa68-8f9a95e28f96`, que falló en el control de
identidad de `DAILY_DECAS` **antes de escribir**: el UUID fuente de TEST no
existe como corrida vigente en PROD. Se cambió únicamente la cola de ese
deployment a `pdd-test-127`, conservando pool y ruta de código. También se
alinearon con esa cola los otros siete deployments manuales de TEST que
seguían asignados a `pdd`. Los deployments PROD quedaron intactos.

## Mecanismo permanente requerido en BACK

No existe un VKM TEST. El camino TEST no debe dirigir transferencias a
SGM/VKM PROD. El servicio BACK, dueño del ciclo de vida PDD, debe ofrecer
un **adaptador simulado de VKM exclusivo de TEST**:

1. Activarlo solo cuando la base efectiva sea `connexa_platform_test` y
   exista una bandera de configuración de TEST. Si la base es PROD o DESA,
   rechazar la operación aunque se envíe la bandera.
2. Al publicar un viaje de TEST, registrar un acuse sintético con IDs
   externos marcados como `TEST-SIM-*` y evidencia `simulated=true`. No
   insertar en `data-sync`, T058 ni `IntNecIN`. No reutilizar el puente
   TEST→PROD.
3. Permitir avanzar por `ACCEPTED`, `PREPARED`, `DISPATCHED` y
   `DELIVERED`, o cancelar/rechazar, aplicando las mismas validaciones de
   cantidad y transiciones que la integración real. Cada acción debe ser
   idempotente, auditable por usuario y visible en la UI como simulada.
4. Reconciliar en **una transacción** importación, líneas, viaje, plan,
   eventos/outbox y reservas. Una cancelación anterior al despacho debe
   liberar `active_planned_quantity` o `active_imported_quantity` según
   corresponda. La entrega simulada debe llevar la importación a estado
   terminal `COMPLETED` y mantener coherencia con las necesidades y el
   stock de TEST. No resolver el bloqueo cambiando solo la cabecera.
5. Ofrecer una acción administrativa de cierre de prueba por `planCode`
   visible, con vista previa del efecto, rechazo si hay IDs externos
   reales o actividad remota, y motivo obligatorio. Usar el endpoint de
   cancelación del dominio cuando su estado permita ese camino; para
   estados intermedios aplicar la misma lógica de conciliación del
   adaptador. Conservar eventos y trazabilidad.

Hasta implementar ese adaptador, las nuevas importaciones de prueba
pueden bloquear la publicación del backlog. El worker TEST debe recibir
los tres archivos actualizados `daily_pipeline.py`, `operational_inputs.py`
y `backlog.py` para devolver `DEGRADED` en ese caso, con el evento
`pdd.backlog.held_active_imports`. Ese cambio permite terminar
`DAILY_DECAS`, pero deja la foto de backlog anterior: no habilita
planificación con datos frescos mientras la importación siga activa.

El origen de las 1.245 reservas heredadas también requiere corrección en
BACK: al cancelar o retirar un plan se deben liberar sus reservas, y la
publicación diaria debe conciliar compromisos vigentes antes de conservar
`active_planned_quantity`. La limpieza de hoy fue puntual para TEST y no
constituye una regla general para PROD.
