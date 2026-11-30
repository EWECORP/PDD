# Especificación de `data-sync.repl.PDD_BRIDGE_LINE`

**Destino de instalación:** SQL Server `data-sync` de PROD.  
**Origen del piloto:** PostgreSQL `connexa_platform_test` (`environment='TEST'`).  
**Destino remoto:** SGM y Valkimia de PROD (`remote_environment='PROD'`).

La tabla es el registro de control del puente Prefect. Guarda **una fila por `pdd_valkimia_import_line`** antes de llamar a SGM. Permite reconocer una respuesta remota ambigua sin repetir el alta y relaciona el ID SGM (`u_id_sincro`) con el ID Valkimia (`ini_id`). No sustituye a `repl.TRANSF_CONNEXA_IN`: cada fila del registro apunta al `id` de su staging mediante `staging_id`.

## Script de creación

Ejecutar [sgm_bridge_dmz_v1.sql](../backend/contracts/sql/sgm_bridge_dmz_v1.sql) en **`data-sync` de PROD**, con una cuenta autorizada para crear tablas e índices. El script comprueba `DB_NAME()='data-sync'`, la existencia del esquema `repl` y de `repl.TRANSF_CONNEXA_IN`; crea la tabla e índices si no existen. Contiene separadores `GO` para SSMS/Azure Data Studio. El flujo Prefect no ejecuta el DDL.

## Columnas

| Columna | Tipo | Uso |
| --- | --- | --- |
| `bridge_line_id` | `bigint IDENTITY` | Clave primaria interna. |
| `environment` | `varchar(4)` | Ambiente de CONNEXA: `TEST`, `DESA` o `PROD`. |
| `remote_environment` | `varchar(4)` | Ambiente de SGM/Valkimia; en este piloto, `PROD`. |
| `valkimia_import_uuid` | `uniqueidentifier` | Cabecera de importación CONNEXA. |
| `valkimia_import_line_uuid` | `uniqueidentifier` | Identidad idempotente de la línea. |
| `dispatch_trip_uuid` | `uniqueidentifier` | Viaje CONNEXA. |
| `dispatch_trip_line_uuid` | `uniqueidentifier` | Línea del viaje. |
| `staging_id` | `int` | `repl.TRANSF_CONNEXA_IN.id`. |
| `terminal` | `char(10)` | Terminal enviado a SGM; `P` más 9 caracteres del UUID de línea. |
| `payload_hash` | `char(64)` | SHA-256 del payload aprobado, incluidos ambos ambientes. |
| `status` | `varchar(20)` | Estado de publicación de la línea. |
| `u_id_sincro` | `int NULL` | ID de transferencia SGM confirmado. |
| `ini_id` | `numeric(12,0) NULL` | `INIId` de Valkimia confirmado. |
| `error_code` | `varchar(80) NULL` | Código de error de la etapa. |
| `error_message` | `varchar(255) NULL` | Mensaje abreviado para operación. |
| `created_at`, `updated_at` | `datetime2(0)` | Marcas de auditoría en horario del servidor SQL. |

## Restricciones y ciclo de vida

- Únicos `(environment, valkimia_import_line_uuid)` y `(environment, dispatch_trip_line_uuid)`: una publicación por línea de origen.
- Único `staging_id`: cada reserva se relaciona con una sola fila de `TRANSF_CONNEXA_IN`.
- Único `(remote_environment, terminal)`: el filtro de terminal no puede identificar dos líneas en el mismo SGM.
- Índices únicos filtrados `(remote_environment, u_id_sincro)` y `(remote_environment, ini_id)` cuando el ID no es nulo: un ID remoto no se atribuye a dos líneas.
- La ruta de ambientes solo puede ser el mismo ambiente en ambos lados o `TEST → PROD`. Cualquier otro cruce se rechaza por `CHECK`.
- Estados admitidos: `RESERVED → SGM_CALLING → SGM_OK → VK_CALLING → VK_OK`. `UNKNOWN` indica resultado remoto ambiguo y requiere conciliación; no autoriza un reintento de alta.

No se declara FK a `TRANSF_CONNEXA_IN`: la captura del staging no muestra una clave primaria o única declarada sobre `id`. La aplicación mantiene la relación y verifica el staging tras las altas. Los UUID de CONNEXA están en esta tabla; `connexa_header_uuid` y `connexa_detail_uuid` quedan nulos en el staging para aislarlo de los retornos legacy.

## Comprobación posterior

Ejecutar [sgm_bridge_preflight_dmz_readonly.sql](../backend/contracts/sql/sgm_bridge_preflight_dmz_readonly.sql) con la identidad que usará el worker. Deben existir la tabla, los índices `ux_pdd_bridge_sgm_id` y `ux_pdd_bridge_ini_id`, y permisos `SELECT`, `INSERT`, `UPDATE` para la cuenta técnica. Para el piloto inicial, la tabla debe estar vacía.

No hay que cargar filas manualmente. El primer `execute=true` reserva una línea dentro de una transacción; la vista previa `execute=false` no escribe en `data-sync`.
