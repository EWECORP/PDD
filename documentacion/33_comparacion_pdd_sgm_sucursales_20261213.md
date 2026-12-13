# Comparación inicial PDD y transferencias SGM/VKM, 13/12/2026

Consulta de solo lectura en CONNEXA PROD (connexa_platform_ms) y
data-sync PROD, que accede a SGM por el linked server DIARCOP001.
Se comparó por sucursal y artículo, en unidades.

**Limitación temporal:** la foto vigente PDD es del 10/12/2026. Las T058
de SGM incluyen altas hasta el 12/12. Las diferencias no son por sí
solas errores de cálculo; se requiere repetir el cruce con el backlog
actualizado antes de activar cada sucursal.

| Sucursal | PDD: artículos | PDD: unidades disponibles | SGM T058 enviadas a VKM: artículos | SGM/VKM ACO: unidades | Artículos comunes PDD-SGM | Cantidad igual en comunes |
|---|---:|---:|---:|---:|---:|---:|
| 5 San Martín | 266 | 19.496 | 36 | 10.296 | 7 | 0 |
| 38 Martínez | 288 | 15.288 | 41 | 2.310 | 15 | 2 |
| 18 Pergamino | 343 | 22.949 | 255 | 32.015 | 101 | 31 |
| 10 Junín | 289 | 26.089 | 409 | 59.523 | 108 | 35 |

PDD comprende deuda abierta D y S en esta foto; E, C y A suman cero
para estas cuatro sucursales. El backlog PDD no tenía reservas activas
tras el descarte del viaje de prueba. Hay líneas con frescura distinta
de CURRENT: 6 en sucursal 5, 2 en 38, 10 en 18 y 10 en 10.

En T058 no apareció M_ENVIADO='N' para estas sucursales: todas las filas
consultadas estaban marcadas 'S'. Al cotejar por artículo, las cantidades
positivas de esas T058 coinciden con las filas VKM en estado ACO. La vista
VKM también contiene filas ACO de cantidad cero, que aumentan el conteo
de registros sin aumentar la deuda. Las filas REM tienen remitidos y no
se sumaron a las cantidades ACO del cuadro.

La coincidencia por artículo entre PDD y SGM es baja en 5 y 38. Por
ejemplo, en la sucursal 5, el artículo 40249 tiene 162 unidades
disponibles en PDD frente a 1.458 en SGM/VKM ACO; en la 38, el artículo
44793 tiene 18 frente a 90. Esto exige conciliación del saldo previo
por artículo antes de generar nuevamente esas transferencias desde
CONNEXA. No sumar las T058 existentes al plan nuevo ni asumir que las
cantidades de PDD y SGM deben ser idénticas: sus fechas y criterios de
generación son distintos.

## Condición de entrada por sucursal

1. Capturar una foto PDD actualizada y volver a comparar artículos y
   cantidades con SGM/VKM ACO en la misma ventana operativa.
2. Inventariar las T058/VKM abiertas de la sucursal y acordar cuáles se
   terminarán en SGM/VKM, cuáles se desestimarán y qué saldo remanente
   podrá planificar CONNEXA. Conservar identidades por artículo.
3. Inhabilitar **solo el alta de nuevas transferencias** desde SGM para
   la sucursal activada; mantener consultas, preparación, remitos,
   seguimiento y correcciones de las transferencias ya abiertas.
4. Activar la sucursal en el registro de despliegue, previsualizar el
   viaje completo y luego publicar mediante el puente. Mantener otras
   sucursales fuera del alcance.

La primera etapa prevista es 38 y 5. La elección entre 18 y 10 queda
pendiente para el lunes 14/12; ambas presentan una carga mayor que las
primeras dos, y 10 tiene la mayor cantidad de T058 abiertas.
