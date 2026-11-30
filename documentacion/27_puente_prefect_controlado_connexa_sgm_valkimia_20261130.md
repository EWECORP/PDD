# PDD — Puente Prefect controlado CONNEXA → SGM → Valkimia

**Fecha:** 2026-11-30  
**Estado:** deployment manual registrado en Prefect (`909805fe-1c37-47c3-8fc1-0ae5cff52382`) y paquete `diarco-pdd-backend==0.20.15` instalado en el virtualenv existente. La primera corrida de vista previa (`b1852201-7fd3-4180-97ba-71fa76624b90`, `cinnamon-bull`, `execute=false`) terminó `Completed` el 30/11/2026; el log confirma `ambiente=TEST`, `VALKIMIA`, `lineas=1`, `incidencias=0`. No se informó ninguna llamada a SQL Server; sigue pendiente el preflight remoto y la exclusión operativa del registro de prueba en PROD.  
**Estado:** deployment manual registrado en Prefect (`909805fe-1c37-47c3-8fc1-0ae5cff52382`) y paquete `diarco-pdd-backend==0.20.15` instalado en el virtualenv existente. La primera corrida de vista previa (`b1852201-7fd3-4180-97ba-71fa76624b90`, `cinnamon-bull`, `execute=false`) terminó `Completed` el 30/11/2026; el log confirma `ambiente=TEST`, `VALKIMIA`, `lineas=1`, `incidencias=0`. Los preflights SQL/Python confirmaron linked server, procedimientos, ODBC 17, permisos y vista VK. El operador confirmó exclusión operativa del registro de prueba y ausencia de otro publicador. Los retornos legacy filtran UUID como se esperaba. **La escritura está bloqueada por una incompatibilidad semántica descubierta en el SP nativo SGM→VK: `@pTerminal` selecciona artículos T056 y no la fila T058.** Se evalúa una ruta alternativa por `U_ID_SINCRO`; no se informó ninguna alta SGM/VK.  
**Ambientes del primer piloto:** origen CONNEXA `connexa_platform_test`; destino `data-sync`, SGM y Valkimia de PROD, porque no hay un SGM/Valkimia de prueba completo. La tabla `data-sync.repl.TRANSF_CONNEXA_IN` de PROD fue informada como vacía el 30/11/2026; volver a comprobarlo antes de cada prueba.  
**Propósito:** operar temporalmente viajes ya publicados en CONNEXA mientras BACK implementa la [API puente](23_especificacion_funcional_api_puente_connexa_sgm_valkimia_20261124.md).

## Fuente y alcance

El flujo `pdd_sgm_bridge_flow` lee **importaciones ya creadas** por CONNEXA en `stock_management.pdd_valkimia_import` y `pdd_valkimia_import_line`. Solo considera importaciones `PENDING`, líneas sin referencias externas y viajes/planes aprobados, con `adapter_code='VALKIMIA'`. Admite `published_quantity=0` cuando la línea está `RESERVED` o `PUBLISH_PENDING`, y `published_quantity=planned_quantity` **solo si sigue `PUBLISH_PENDING`**. El viaje de prueba entregado tiene esta segunda forma: la cantidad ya figura completa aunque todavía no hay IDs externos. Una cantidad parcial o una línea ya `PUBLISHED` sin IDs externos queda fuera. El flujo no crea planes, viajes, importaciones ni cantidades; usa `imported_quantity` y `units_per_package` de **la misma fila** de `pdd_valkimia_import_line`. No consulta `detail.lines[]` ni recalcula el factor desde el catálogo logístico. Si `units_per_package` es nulo o inválido, bloquea la línea antes de llamar a SGM.

`adapter_code` es la columna que distingue el destino de cada importación. Para las importaciones actuales CONNEXA genera `VALKIMIA`; el flujo usa ese valor por defecto y rechaza otro código.

El piloto admite CD 41, `UNIT`, factor entero de 1 a 999 y conversión exacta a bultos con tres decimales. Bloquea `KG`/pesables, líneas sin factor, diferencias entre cantidad importada y planificada y dos líneas del mismo artículo/sucursal en un mismo lote. La conversión `q_bultos = imported_quantity / units_per_package` y la semántica de `f_alta` requieren validación con SGM mediante ejemplos reales antes de habilitar escritura.

## Secuencia de una línea

1. **Vista previa (`execute=false`, valor por defecto):** consulta PostgreSQL operativo, valida y devuelve IDs, cantidades, bultos y problemas. No conecta ni escribe en SQL Server.
2. **Preflight real:** comprueba la base `data-sync`, la tabla de control, el staging y la vista de Valkimia. La [especificación de `PDD_BRIDGE_LINE`](28_especificacion_tabla_pdd_bridge_line_data_sync_20261130.md) y su [script de creación](../backend/contracts/sql/sgm_bridge_dmz_v1.sql) se aplican por cambio controlado; el flujo no ejecuta DDL.
3. **Reserva idempotente:** inserta una fila en `repl.TRANSF_CONNEXA_IN` con `estado=estado_vk='PDD_BRIDGE'` y su registro único en `repl.PDD_BRIDGE_LINE`, dentro de una transacción SQL Server. Los SP legacy globales solo reclaman estados `PENDIENTE/ERROR`, por lo que no toman estas filas. Los UUID `connexa_header_uuid` y `connexa_detail_uuid` quedan **nulos en staging** para no entrar en los retornos legacy; sus identidades están en `PDD_BRIDGE_LINE`. Tras cada alta remota, comprueba que el staging quedó asociado al ID esperado.
4. **Alta SGM:** llama por `data-sync` al `SD03_TRANSF_ALTA_DETALLE` del linked server SGM con terminal técnico derivado del UUID de línea y `M_CONECTION='N'`. Exige `RC=0` y `u_id_sincro>0`. Un `RC=98`/duplicado no se suma automáticamente a otra transferencia; se marca `UNKNOWN` para revisión.
5. **SGM → VK (ruta en revisión):** el código actualmente llama a `SD03_GERENCIA_SINCRO_IDA_VK` y verifica una sola fila `IntNecIN` por `INIIdSincro`, artículo, origen, destino, factor y cantidad. La definición instalada reveló que `@pTerminal` consulta la selección de artículos `T056_ARTICULOS_SELEC_GEREN`; no identifica una fila T058 por su terminal. Por eso esta ruta **no está habilitada para escritura**. Se evalúa la ruta histórica `SD03_TRANSF_ALTA_DETALLE_VK` con el `U_ID_SINCRO` concreto. `VK_OK` acreditaría publicación, no preparación, remito ni entrega.
6. **Resultado ambiguo:** todo timeout o error después de iniciar una llamada remota queda `UNKNOWN` o `*_CALLING` en el registro DMZ. Corridas posteriores no repiten el alta. `reconcile_only=true` permite reconsultar `IntNecIN` para una línea con `u_id_sincro`, sin invocar un nuevo SP de alta.

La definición capturada de `repl.SP_PUBLICAR_TRANSF_CONNEXA_VK` del 11/09/2026 llama al procedimiento nativo de SGM; el archivo histórico `scripts/pull/SQL_Stored_Procedures/SP_PUBLICAR_TRANSF_CONNEXA_VK.sql` invoca directamente un SP Valkimia. **No son equivalentes.** El flujo desplegado usa la ruta nativa capturada, pero su semántica de terminal resultó incompatible con el aislamiento por línea requerido; no debe ejecutarse con escritura. Tampoco invoca los SP `repl.SP_PUBLICAR_TRANSF_CONNEXA_SGM/VK` que recorren toda la cola legacy.

## Despliegue progresivo

| Etapa | Configuración | Evidencia para avanzar |
| --- | --- | --- |
| 1. Preflight PROD | Instalar paquete con extra `sgm-bridge` y usar el ODBC Driver 17 disponible en el servidor. Ejecutar [diagnóstico DMZ](../backend/contracts/sql/sgm_bridge_preflight_dmz_readonly.sql), [validación remota](../backend/contracts/sql/sgm_bridge_preflight_remote_prod_readonly.sql) y [comprobación desde Python](../backend/tools/sgm_bridge_preflight_runtime.py), todos de solo lectura. Verificar columna `pdd_valkimia_import_line.units_per_package`, permisos, linked server y SP instalados. | Coinciden base, factor, ruta SGM/VK y cuenta técnica; se conoce cómo aislar los registros de prueba en cada sistema. |
| 2. Registro DMZ | Aplicar [DDL del registro de control](../backend/contracts/sql/sgm_bridge_dmz_v1.sql) en `data-sync` PROD mediante cambio controlado. | Existen `PDD_BRIDGE_LINE` y ambos índices de identidad; el diagnóstico vuelve sin faltantes. |
| 3. Vista previa TEST → PROD | Elegir `trip_uuid` y `line_uuid` de un viaje de prueba con la [consulta PG de solo lectura](../backend/contracts/sql/sgm_bridge_pilot_candidate_test_to_prod_readonly.sql). Usar el [deployment manual DMZ](../backend/prefect.dmz-bridge.yaml) con `.env` propio, `execute=false`, `max_lines=1` y sin schedule. | Vista previa de una línea sin incidencias, cantidad y factor coincidentes con CONNEXA. |
| 4. Piloto PROD | Cerrar altas manuales SGM para el alcance, excluir el registro de prueba del tratamiento operativo y confirmar que el publicador API/outbox está desactivado. Habilitar gates y correr una sola línea. | Una fila SGM, un `u_id_sincro`, un `INIId`, referencias PDD y ninguna duplicación; comprobar marcas reales en SGM y VK. |
| 5. Operación controlada | Mantener `max_lines=1` y sin schedule durante todo el cruce TEST → PROD. Una ampliación posterior requiere nuevo alcance y validación independiente; `PDD_SGM_BRIDGE_INTERVAL_PROD` continúa desactivado. | Métricas, conciliación y responsables operativos definidos. |

El worker Prefect debe poder conectar a PostgreSQL operativo y a `data-sync`. **La visibilidad de `data-sync` a SGM/VK no demuestra que el worker llegue a `data-sync`**: comprobar esa conexión. El host de despliegue indicado es el Windows Server `10.54.200.92`, con raíz real `E:\ETL\ETL_DIARCO` confirmada en la consola del servidor; el script `start_worker_dmz.ps1` apunta a ese directorio y al pool `dmz-diarco`. La dependencia Python `pyodbc` está instalada y el servidor informa `ODBC Driver 17 for SQL Server`; el `.env.sgm-bridge` ya fue ajustado por el operador a ese controlador. Falta probar una conexión SQL real desde Python con ese `.env`.

El preflight DMZ ejecutado el 30/11/2026 por `eettlin/dbo` encontró `PDD_BRIDGE_LINE`, `remote_environment` de longitud 4, ambos índices únicos y las tablas de staging/control vacías. Ese resultado no acredita los permisos de la **cuenta técnica del worker** ni la firma instalada de los SP remotos; verificar ambas cosas con la identidad que ejecutará el flujo antes de habilitar escritura.

### Variables de configuración

El deployment `prefect.dmz-bridge.yaml` indica `PDD_BRIDGE_ENV_PATH=E:/ETL/ETL_DIARCO/PDD/backend/.env.sgm-bridge` solo para sus corridas. El flujo carga ese archivo al inicio; el worker mantiene su `.env` existente para los demás trabajos. Copiar la [plantilla sin secretos](../backend/.env.sgm-bridge.example) al archivo real en el servidor, completando las variables operativas PDD (`PDD_OPERATIONAL_*`) y las del puente:

```text
PDD_BRIDGE_SQL_SERVER=<host data-sync>
PDD_BRIDGE_SQL_PORT=1433
PDD_BRIDGE_SQL_USER=<usuario tecnico>
PDD_BRIDGE_SQL_PASSWORD=<secreto fuera del repositorio>
PDD_BRIDGE_SQL_DRIVER=ODBC Driver 17 for SQL Server
PDD_BRIDGE_TRUST_SERVER_CERTIFICATE=no
PDD_BRIDGE_SGM_LINKED_SERVER=<linked server validado>
PDD_BRIDGE_REMOTE_ENVIRONMENT=PROD
PDD_BRIDGE_ENABLE_WRITES=false
PDD_BRIDGE_SGM_CALL_CONFIRMED=false
PDD_BRIDGE_NATIVE_VK_CONFIRMED=false
PDD_BRIDGE_QUANTITY_MAPPING_CONFIRMED=false
PDD_BRIDGE_API_PUBLISHER_DISABLED=false
PDD_BRIDGE_LEGACY_RETURNS_CONFIRMED=false
PDD_BRIDGE_ALLOW_TEST_TO_PROD=false
PDD_BRIDGE_ALLOW_UNSCOPED_PROD=false
```

Para el piloto, los gates de escritura deben fijarse según la evidencia real del ambiente; no forman parte de `prefect.yaml`. Configurar `PDD_OPERATIONAL_TARGET_ENV=TEST`, `PDD_OPERATIONAL_PG_DB=connexa_platform_test`, `PDD_BRIDGE_REMOTE_ENVIRONMENT=PROD` y, solo tras validar el cruce, `PDD_BRIDGE_ALLOW_TEST_TO_PROD=true`. El guard `PDD_OPERATIONAL_ALLOW_PRODUCTION` aplica cuando el origen es CONNEXA PROD; no se usa para este origen TEST. El cruce TEST → PROD exige `trip_uuid`, `line_uuid` y `max_lines=1` incluso si el parámetro de ejecución cambia. Separar credenciales, servidor remoto y configuración por ambiente.

El primer preflight Python del 30/11/2026 falló al conectar con `data-sync`: ODBC 17 informó cadena de certificado TLS no confiable. No llegó a consultar la base. El puente fija `Encrypt=yes`; los scripts legacy de `ETL_DIARCO/scripts/pull` usan `Encrypt=yes;TrustServerCertificate=yes` en esa misma ruta. Para repetir el piloto en esa red interna, cambiar **solo en el `.env.sgm-bridge` real** `PDD_BRIDGE_TRUST_SERVER_CERTIFICATE=yes` y ejecutar nuevamente el preflight de solo lectura. La conexión seguirá cifrada, pero no comprobará la identidad del servidor por certificado. El arreglo permanente es un certificado SQL emitido por una CA confiable para el host usado y volver a `no`.

En ese mismo error ODBC también informó `Invalid connection string attribute`. Se quitó `Connection Timeout` de la cadena y el límite de login de diez segundos se pasa a pyodbc como `connect_args={"timeout": 10}`. Copiar `backend/pdd_backend/jobs/sgm_bridge.py` actualizado al mismo destino del servidor antes de repetir el preflight. La instalación editable ya realizada lee el archivo actualizado; no necesita reinstalación ni un nuevo deployment.

### Operación manual

El flujo anterior estaba en `ETL_DIARCO\scripts\pull`. Este flujo se despliega desde `E:\ETL\ETL_DIARCO\PDD\backend` y usa **el mismo worker Windows `dmz-diarco`** mediante el paso `set_working_directory` del manifiesto; no se modifica el flujo anterior. Copiar el código PDD a esa ruta del worker e instalar el paquete en el virtualenv `E:\ETL\ETL_DIARCO\venv` indicado por `start_worker_dmz.ps1`. Comprobar que ambos ejecutables existen en ese virtualenv antes de instalar. Configurar allí `.env.sgm-bridge` a partir de la plantilla, sin versionar secretos.

Para copiar desde `C:\ETL\PDD\backend`, el mínimo del piloto es `pyproject.toml`, `prefect.dmz-bridge.yaml`, `.env.sgm-bridge.example` y el directorio `pdd_backend` completo, conservando su estructura interna. Los diagnósticos de solo lectura en `contracts/sql/sgm_bridge_preflight_dmz_readonly.sql` y `contracts/sql/sgm_bridge_preflight_remote_prod_readonly.sql` pueden copiarse aparte para ejecutarlos desde el servidor. No volver a aplicar el DDL `sgm_bridge_dmz_v1.sql`: `PDD_BRIDGE_LINE` ya existe en PROD. El manifiesto dedicado evita desplegar `prefect.yaml` o `prefect.prod.yaml` para este piloto; el `.env` del worker y el flujo de `scripts/pull` conservan su configuración.

Para comprobar la conexión real del puente a `data-sync` sin escribir, copiar además `backend/tools/sgm_bridge_preflight_runtime.py` al mismo subdirectorio `tools` del servidor y ejecutar `& 'E:\ETL\ETL_DIARCO\venv\Scripts\python.exe' 'E:\ETL\ETL_DIARCO\PDD\backend\tools\sgm_bridge_preflight_runtime.py'`. El script carga el `.env.sgm-bridge`, valida ODBC, base, permisos, linked server, parámetros remotos y vista VK. Debe terminar en `PREFLIGHT_OK`; no ejecuta SP de alta ni modifica tablas.

El [SQL separado de guardas finales](../backend/contracts/sql/sgm_bridge_final_guards_prod_readonly.sql) se ejecutó sobre `data-sync` PROD: las cuatro `header_uuid_guard` y las dos `detail_uuid_guard` requeridas valen 1. La captura de firmas de procedimientos no comprobaba el uso real de `@pTerminal`.

La cuenta mapeada `eettlin_read` puede ejecutar el procedimiento nativo, pero no ver su definición (`VIEW DEFINITION=0`); el objeto no está cifrado. La [consulta directa de solo lectura](../backend/contracts/sql/sgm_bridge_native_terminal_dba_readonly.sql) en `DiarcoP` permitió inspeccionar `@pTerminal`. La condición observada consulta `T056_ARTICULOS_SELEC_GEREN`, no la identidad de la fila T058. Mantener `PDD_BRIDGE_NATIVE_VK_CONFIRMED=false` para esta ruta. No ejecutar el SP como prueba de lectura.

La consulta directa ya devolvió la definición del procedimiento; la captura de SSMS mostraba solo el comienzo de esa celda. El mismo archivo contiene ahora una segunda consulta que extrae cada aparición de `@pTerminal` con contexto para revisar el predicado sin compartir todo el SP.

Las tres apariciones capturadas de `@pTerminal` muestran una condición sobre `T056_ARTICULOS_SELEC_GEREN.C_TERMINAL`, que selecciona artículos, no la transferencia T058 por `C_TERMINAL`. El terminal técnico `PFF8E22E96` puede no tener el artículo 12025 seleccionado y, si lo tiene, la llamada puede alcanzar otras transferencias pendientes del mismo artículo. **Mantener todos los gates de escritura en `false` y no ejecutar `execute=true` con el código actualmente desplegado.** El [diagnóstico de ruta directa VK](../backend/contracts/sql/sgm_bridge_direct_vk_route_probe_prod_readonly.sql) comprueba T056/T058 y la firma del SP alternativo sin invocarlo. La ruta nueva requerirá cambio de código, pruebas y despliegue antes del piloto.

En el servidor, crear `E:\ETL\ETL_DIARCO\PDD\backend\.env.sgm-bridge` a partir de la plantilla y completar credenciales y hosts reales. Mantener todos los gates de escritura en `false` durante la primera vista previa. Comprobar que el servicio worker ve esta ruta, que el pool activo se llama `dmz-diarco` y que su cuenta puede conectar a CONNEXA TEST y `data-sync` PROD.

`prefect deploy` registra solamente el nuevo deployment en el pool **existente** `dmz-diarco` y la cola **existente** `default`. No ejecutar `prefect worker start` ni crear otro worker o pool. Si Prefect propone crear un pool, detener el comando y revisar la conexión al orquestador.

El primer registro del deployment se hizo antes de que terminara `pip install`; ambos comandos concluyeron correctamente. Antes de lanzarlo, comprobar en la UI o con `prefect deployment inspect` que el deployment registrado conserva `E:/ETL/ETL_DIARCO/PDD/backend` como directorio de trabajo y `E:/ETL/ETL_DIARCO/PDD/backend/.env.sgm-bridge` como `PDD_BRIDGE_ENV_PATH`. Si quedaron las rutas anteriores, copiar el manifiesto corregido y volver a ejecutar únicamente `prefect deploy`. La advertencia de pip `Ignoring invalid distribution ~refect` no detuvo esta instalación, pero requiere revisar ese virtualenv si aparecen fallas de importación de Prefect.

Desde `E:\ETL\ETL_DIARCO\PDD\backend` en el servidor DMZ, con acceso a `connexa_platform_test` y a `data-sync` PROD, ejecutar **cada línea por separado, en este orden**:

Los comandos llaman directamente a `venv\Scripts\python.exe` y `prefect.exe`: usan el mismo entorno virtual que se obtendría al ejecutar `Activate.ps1`. La activación es opcional para esta consola.

```powershell
Test-Path 'E:\ETL\ETL_DIARCO\venv\Scripts\python.exe'
Test-Path 'E:\ETL\ETL_DIARCO\venv\Scripts\prefect.exe'
Test-Path 'E:\ETL\ETL_DIARCO\PDD\backend\.env.sgm-bridge'
$env:PREFECT_API_URL = 'https://orquestador.connexa-cloud.com/api'
& 'E:\ETL\ETL_DIARCO\venv\Scripts\python.exe' -m pip install -e 'E:\ETL\ETL_DIARCO\PDD\backend[sgm-bridge]'
& 'E:\ETL\ETL_DIARCO\venv\Scripts\python.exe' -c "import pdd_backend, pyodbc; print('dependencias OK')"
& 'E:\ETL\ETL_DIARCO\venv\Scripts\prefect.exe' deploy --prefect-file prefect.dmz-bridge.yaml --name PDD_SGM_BRIDGE_TEST_TO_PROD_MANUAL
& 'E:\ETL\ETL_DIARCO\venv\Scripts\prefect.exe' deployment run 'PDD - Puente controlado Connexa SGM Valkimia/PDD_SGM_BRIDGE_TEST_TO_PROD_MANUAL' --param trip_uuid=021f5590-887c-4170-a177-35ae3a92a4ef --param line_uuid=ff8e22e9-622f-4bc6-bef2-d7a722aa4123 --param max_lines=1 --param execute=false --watch
```

El último comando es solo lectura y usa la línea piloto de 1 unidad, artículo 12025, sucursal 10. Se usan opciones `--param clave=valor` porque PowerShell 5.1 puede quitar las comillas internas del JSON pasado por `--params`. La vista previa confirmó origen `TEST`, `q_bultos=1`, `q_factor=1`, `sgm_user=CONNEXA`, `sgm_terminal=PFF8E22E96` e incidencias vacías. **No cambiar a `--param execute=true` con la implementación actual.** Una reconsulta sin alta usa `--param reconcile_only=true`, `--param execute=false` y `line_uuid` explícito. El deployment `PDD_SGM_BRIDGE_PROD_MANUAL` queda reservado para un origen CONNEXA PROD; no usarlo en este piloto.

Para la primera corrida, consultar `& 'E:\ETL\ETL_DIARCO\venv\Scripts\prefect.exe' flow-run logs b1852201-7fd3-4180-97ba-71fa76624b90`. `Completed` acredita que la vista previa terminó, pero el log debe indicar `lineas=1` e `incidencias=0`; `lineas=0` también termina correctamente y no valida el piloto. Si las incidencias no son cero, revisar el resultado detallado antes de habilitar escritura.

### Identificación y exclusión de registros de prueba en PROD

El puente guarda `vchUsuario='CONNEXA'` y `vchTerminal='P'` más nueve caracteres del UUID de línea en `TRANSF_CONNEXA_IN`. Pasa ese usuario y terminal al SP de alta SGM. La vista previa muestra `sgm_user` y `sgm_terminal` **antes de escribir**. El registro `PDD_BRIDGE_LINE` guarda los UUID de importación, línea y viaje, y los relaciona con `u_id_sincro` (SGM) e `INIId` (Valkimia). Estos valores permiten identificar inequívocamente **la línea piloto** en la DMZ.

Los procedimientos y vistas de retorno legacy capturados leen filas con `connexa_header_uuid` informado. Por eso el staging del puente deja ambos UUID legacy nulos; confirmar que la versión **instalada en PROD** conserva ese filtro antes de fijar `PDD_BRIDGE_LEGACY_RETURNS_CONFIRMED=true`. No reemplazar esta verificación por la observación de que la tabla estaba vacía.

La vista de Valkimia expone `INIUsuReg` e `INIObs`, pero las definiciones disponibles no prueban que conserven la marca `CONNEXA` ni que Valkimia ignore la transferencia. `CONNEXA` tampoco distingue un piloto de futuras transferencias productivas del mismo origen. Antes de `execute=true`, verificar el criterio concreto de exclusión en SGM y VK; para el primer registro, usar sus IDs exactos y revisar qué marcas persistieron. El SP nativo marca la transferencia SGM como enviada y crea `IntNecIN`, con efecto operativo real. Al confirmarse `VK_OK`, el flujo también marca la línea y el viaje como **publicados en CONNEXA**; se confirmó que los registros del piloto son viajes de prueba para los que ese cambio de estado es aceptable.

Después de la única corrida, consultar en `data-sync` con el UUID de línea:

```sql
SELECT b.status, b.valkimia_import_uuid, b.valkimia_import_line_uuid,
       b.u_id_sincro, b.ini_id,
       s.id AS staging_id, s.vchUsuario, s.vchTerminal,
       s.connexa_header_uuid, s.connexa_detail_uuid,
       s.estado, s.estado_vk
FROM repl.PDD_BRIDGE_LINE AS b
JOIN repl.TRANSF_CONNEXA_IN AS s ON s.id = b.staging_id
WHERE b.environment = 'PROD'
  AND b.valkimia_import_line_uuid = CONVERT(uniqueidentifier, '<uuid-linea>');

SELECT INIId, INIIdSincro, INIUsuReg, INIObs, INIEst
FROM repl.V_VALKIMIA_ESTADO_TRANFERENCIAS
WHERE INIIdSincro = <u_id_sincro>;
```

Esperar `VK_OK`, ambos estados staging `PROCESADO`, un solo `INIId` y referencias externas en CONNEXA. Repetir la vista previa de esa línea debe dar `selected=0`. Si aparece `UNKNOWN` o queda `*_CALLING`, detener el lote y conciliar por los IDs; no repetir el alta.

## Verificaciones y límites actuales

- Pruebas locales: validación de cantidades/factor, lectura de la columna por línea, ausencia de reintento tras timeout, y schedules inactivos. No se hizo una llamada real a SGM/VK porque no hay credenciales ni controlador ODBC en este entorno.
- La tabla DMZ conserva una identidad por import line, el stage ID, `u_id_sincro`, `INIId`, hash y estado. `UNKNOWN` requiere investigación; no se reinicia con un simple cambio manual de estado.
- La confirmación `VK_OK` actualiza `external_reference`/`external_line_reference` y el estado de la línea. El viaje/plan solo se marca completamente publicado cuando **todas sus líneas tienen ambos IDs externos**; no se usa `published_quantity` para ese cierre porque CONNEXA ya puede haberla llenado antes del alta remota. Los estados posteriores de WMS y los remitos siguen el diseño de [conciliación](21_integracion_connexa_sgm_valkimia_intnecin_intsalout_20261119.md); este flujo de **envío** no imputa despacho ni libera saldo.
- La API BACK y este puente no pueden publicar la misma línea en paralelo. Mantener un único emisor activo por ambiente/adapter y conciliar las abiertas antes del cambio de camino.
- Antes de `execute=true`, confirmar que el worker API/outbox para este `adapter_code` está detenido o no fue desplegado; fijar `PDD_BRIDGE_API_PUBLISHER_DISABLED=true`. El flujo no consume ni marca los mensajes outbox de BACK: el equipo BACK debe definir cómo cerrarlos o excluirlos para que no sean reenviados cuando la API entre en servicio.
- El guard del cálculo diario que bloquea importaciones activas permanece vigente; la operación continua con viajes activos necesita la proyección de reservas y conciliación por línea definida en el diseño PDD.
