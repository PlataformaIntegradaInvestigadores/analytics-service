# Operación consolidada del catálogo

Este documento amplía el PR #28. No modifica el FAA, el protocolo científico ni servicios ajenos. El primer job institucional terminó con error y sin `completion.json`; su causa sigue pendiente de diagnóstico en el servidor. Ninguna prueba local demuestra el éxito de esa carga.

## Revisión y operación

Una aprobación del conjunto habilita las siguientes operaciones versionadas desde `develop`, con revisión desplegada igual a `GITHUB_SHA` y concurrencia exclusiva con el despliegue. Cada consulta o ejecución posterior usa los inputs de Actions; no necesita cambiar código ni otro PR. Un defecto nuevo de código o un cambio metodológico sí requiere revisión. No hay consola arbitraria, comandos personalizados ni acceso a otros servicios como escritura.

| Acción | Propósito y límites |
|---|---|
| `preflight` | Integridad FAA/protocolo, imagen, permisos y disco. No demuestra conexión ni calidad del catálogo. |
| `catalog-probe` | GET de una página de tamaño 1, usando URL y red configuradas. Solo estado HTTP, total y presencia de campos. Sin montar almacenamiento. |
| `catalog-audit` | Lectura paginada hasta 500 páginas de 500 registros; detecta ciclos/cambios de total y agrega errores de curación, duplicados, campos ausentes y años de documentos curados. No publica documentos, no cambia datos, no repara ni oculta rechazos. `completed` indica fin del recorrido, no ausencia de errores: revisar `counts` y `count_matches`. |
| `list-runs` | Hasta 50 identificadores registrados y presencia de comprobante; no confundir presencia con validación. |
| `status` | Estado real del contenedor. Si falló: OOM, excepción, código conocido y ubicaciones del código; nunca registros originales. |
| `report` | Une preflight, estado y última fase conocida del estudio. Una fase desconocida o archivo parcial se informa como ausencia. |
| `prepare-worker` | Construye solo si la imagen no está disponible. |
| `refresh-worker` | Reconstruye explícitamente el worker con la revisión aprobada y desplegada aunque exista una imagen anterior. Impide hacerlo con otro job registrado activo; reserva mínima 2 GiB y copia previa de configuración. |
| `start` | Crea una ejecución nueva. No sobrescribe directorios ni arranca si otro job registrado está activo. |
| `retry` | Exige `catalog_previous_run_id` fallido y detenido, y `catalog_run_id` nuevo. Registra `retry_of` y conserva originales. No reanuda artefactos parciales ni corrige automáticamente la causa. |
| `stop` | Parada explícita con plazo de 30 s, solo del ID registrado cuyo nombre y etiqueta confirman `catalog-job` de esa ejecución. Conserva contenedor y archivos. |
| `verify` | Comprueba offline integridad, API y coherencia del mapa/documentos con la imagen registrada. No valida login ni personas. |
| `activate` | Solo después de verificar; respalda .env, recrea exclusivamente analytics y comprueba salud. Una repetición exitosa no reemplaza el respaldo original. El login queda pendiente. |
| `rollback` | Restaura el respaldo asociado, recrea analytics y conserva la publicación y los artefactos para estudio. |

## Procedimiento para la ejecución fallida

1. Tras integrar y desplegar el conjunto, ejecutar `report` para `platform-actions-first-load`. No ejecutar nuevamente `start` con ese identificador.
2. Ejecutar `catalog-probe`; si hay dudas de curación, conteos o contrato, ejecutar `catalog-audit`. Los resultados son diagnósticos, no una autorización para eliminar artículos o inventar fechas.
3. Clasificar la causa con la evidencia:
   - Red/HTTP: conservar el estado y consultar disponibilidad/configuración autorizada. No cambiar URL o credenciales por conjetura.
   - Disco/permisos/OOM: no limpiar ni alterar recursos ajenos. Reservas de 512 MiB/2 GiB son mínimos operativos, no garantías de capacidad del estudio.
   - Curación/contrato: usar contadores y ubicaciones para preparar una corrección fundamentada. No desactivar validaciones para lograr un comprobante.
   - Código/modelo: corregir y probar por PR; después desplegar y usar `refresh-worker`, ya disponible sin otra modificación del operador.
4. Repetir preflight y probe. Ejecutar `retry` con nuevo identificador y anterior `platform-actions-first-load`; consultar status/report durante la ejecución. Evitar múltiples reintentos ciegos.
5. Exigir `running=false`, código cero y comprobante; ejecutar verify y revisar resultados/temas antes de activar. Confirmar datos institucionales, periodos y cobertura. Activar no equivale a aceptación humana.
6. Probar login normal, gateway, filtros, paginación, afinidad y correspondencia entre publicación/API/interfaz. Si falla salud en activación, el operador intenta restaurar; si falla la recuperación, detener operaciones y conservar el diagnóstico.

## Ejemplo de solicitud

POST al workflow registrado `ci.yml/dispatches`, con cuerpo:

```json
{"ref":"develop","inputs":{"catalog_action":"retry","catalog_run_id":"platform-load-retry-01","catalog_previous_run_id":"platform-actions-first-load"}}
```

Los tres inputs no admiten comandos. La rama predeterminada main puede mostrar un formulario antiguo: usar dispatch API a develop como en las ejecuciones previas. Mantener los secretos FAA dedicados; no añadir secretos como inputs.

## Qué exige aún una nueva revisión

Las operaciones anteriores son observación y acciones previamente delimitadas. No garantizan que desaparezcan defectos desconocidos del adaptador o del modelo. Los cambios de código, dependencias o criterios científicos siguen el flujo de PR. Se evita un PR para cada consulta de estado, diagnóstico, renovación de imagen o reintento; no se evita la revisión de correcciones reales.

## Preparación paralela

El protocolo y generador de evaluación se describen en `preparacion-evaluacion-usuarios.md`. Su preparación funciona sin staging. Las observaciones reales, la aceptación funcional institucional y las conclusiones humanas permanecen pendientes.
