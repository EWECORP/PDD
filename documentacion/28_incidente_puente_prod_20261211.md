# Incidente del puente PDD PROD del 11/12/2026

Estado de la revisión: **descarte de CONNEXA preparado y simulado; no aplicado**.
La eliminación/desestimación de registros VKM es manual y todavía no se
verificó desde esta estación. data-sync no respondió desde esta red; el
diagnóstico remoto debe ejecutarse desde SSMS o el servidor DMZ.

## Identidades y estado observado el 13/12/2026

- Plan PD-2026-12-10-4647, UUID
  84319281-e17b-48f9-bcde-d83eeeb0972e, fecha de negocio 10/12,
  PARTIALLY_PUBLISHED.
- Viaje PV-2026-12-11-1216, UUID
  12eab38c-352b-4432-a29d-6994b816f31b, PUBLISH_PENDING.
- Importación 08c92e48-1ef6-4a49-b9e5-4718ceefc18f, PENDING,
  adaptador VALKIMIA, CD 41. Es la única importación activa de ese CD,
  por lo que activa el guard de jobs/backlog.py que detiene la publicación
  diaria.
- 208 líneas, 15.457 unidades. Las 208 tienen la cantidad publicada en
  CONNEXA, pero 207 siguen en PUBLISH_PENDING sin referencias externas.
  Una está en PUBLISHED: artículo 43015, sucursal 10, 12 unidades,
  factor 6, línea 92df8399-cd03-4c0a-85b1-8c509167eb96,
  SGM 10412599, VKM 167558132.
- No hay cantidad aceptada, preparada, despachada, entregada, cancelada
  ni rechazada en las líneas CONNEXA. El plan tiene un viaje y una parada
  PLANNED; no hay eventos de ejecución, eventos de lote, despachos ni
  asignaciones de fuente. El outbox correspondiente sigue PENDING,
  con cero intentos.
- Las 208 reservas del backlog vigente suman 15.457 unidades. Las 208
  líneas están en el snapshot actual del 10/12; no hay saldo importado
  activo en esas líneas.

Esto confirma el estado **en CONNEXA**, no prueba que solo una fila haya
entrado en VKM: el SP nativo SGM selecciona por artículo y puede arrastrar
otras T058 preexistentes. Conservar la evidencia SGM/VKM antes de eliminar
filas remotas.

## Secuencia para cerrar el incidente

1. Mantener deshabilitada la publicación del puente para este viaje y no
   reintentar execute=true ni reconcile_only=true. Ejecutar el
   [diagnóstico data-sync de solo lectura](../backend/contracts/sql/sgm_bridge_incident_20261211_data_sync_readonly.sql)
   en data-sync PROD. Verificar todas las filas del ledger, estados
   ambiguos, identidades SGM/VKM y otras T058 del artículo 43015 que
   pudieron ser seleccionadas por la llamada nativa.
2. Operaciones confirma que las filas VKM correspondientes no tuvieron
   preparación ni remito y realiza la eliminación/desestimación manual
   prevista. Documentar qué INIId se trató. Revisar la fila SGM
   10412599 y su marca M_ENVIADO; la cancelación CONNEXA no modifica
   SGM, VKM, TRANSF_CONNEXA_IN ni PDD_BRIDGE_LINE.
3. Ejecutar la [simulación PostgreSQL](../backend/contracts/sql/sgm_bridge_incident_20261211_retire_prod_dry_run.sql)
   en connexa_platform_ms. Tiene guards de identidad, estado, cantidades,
   progreso, reservas, outbox y lock del puente. Termina en ROLLBACK.
   Resultado observado el 13/12: SIMULACION_OK; 208 líneas y 15.457
   unidades canceladas, outbox DEAD_LETTER, cero importaciones activas
   dentro de la transacción; el ROLLBACK confirmó que no se persistió.
4. Con la conciliación remota resuelta, ejecutar el
   [script de aplicación](../backend/contracts/sql/sgm_bridge_incident_20261211_retire_prod_apply.sql)
   una sola vez. Difiere de la simulación solo en el encabezado y el
   COMMIT final. Si cualquier guard falla, no forzar estados manualmente:
   tomar una foto nueva y ajustar el retiro a la situación real.
5. Verificar en CONNEXA que plan, viaje e importación estén CANCELLED,
   que las 208 líneas estén canceladas, las reservas en cero, el outbox
   DEAD_LETTER y las importaciones activas del CD 41 en cero. Confirmar
   separadamente la disposición final SGM/VKM. Recién entonces reanudar
   los procesos diarios. Una planificación nueva debe tomar un snapshot
   actualizado, sin reutilizar este viaje.

El script del canario del 07/12/2026 apunta a otras identidades y tres
líneas; **no sirve** para este incidente.
