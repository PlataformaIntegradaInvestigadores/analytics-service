# Recuperación de la primera carga institucional

## Evidencia obtenida en staging

- PR #28 integrado en `4bf9590`; CI y despliegue correctos, ejecución `52075806288`.
- El despliegue eliminó `analytics-catalog-platform-actions-first-load` al usar `--remove-orphans`. Los registros lo confirman a las 07:37:22 UTC del 27-12-2026. Esto impide recuperar el traceback anterior; no demuestra por sí solo por qué terminó originalmente con código 1.
- La auditoría de solo lectura `52076170924` recorrió 56 páginas: 27.754 recibidos, 27.754 identificadores únicos y conteos coincidentes. Detectó un error `missing_field` de curación y 1.047 resúmenes ausentes. No hubo discrepancias de paginación ni duplicados de identificador en ese recorrido.
- El adaptador anterior aborta al encontrar cualquier rechazo de curación. Es un bloqueo reproducible frente al registro inválido observado. No se inventa el contenido ausente ni se desactiva la validación para completar la carga.

## Corrección conjunta

1. El deploy y su recuperación recrean solo `analytics-service`, sin eliminar contenedores huérfanos. Los nuevos jobs usan el proyecto Compose independiente `analytics-catalog-jobs`, conservando la red externa existente.
2. Si Docker informa explícitamente que un contenedor registrado ya no existe, se devuelve `container_missing`; permisos y otros errores del daemon siguen siendo errores. La última observación terminal se guarda en el estado operativo para conservar un diagnóstico agregado. Sin observación previa, el código de salida es desconocido (`null`), nunca cero inventado.
3. Es posible iniciar una ejecución nueva con relación `retry_of` cuando la anterior terminó mal o su contenedor desapareció sin comprobante. No se sobrescriben archivos y no se reintentan ejecuciones activas o con `completion.json`.
4. Bronze conserva todos los registros originales recibidos. Silver conserva los válidos; los rechazados por curación se registran en `silver_catalog_rejections`, con identificador y códigos. La regla se versiona como `catalog-quarantine-v1`. Identificadores inválidos, conflictos, cambios de total y errores estructurales siguen bloqueando la carga.
5. Debe cumplirse `recibidos = aceptados en Silver + rechazados`. Si ninguno es válido, se detiene la publicación. Un resumen ausente no se convierte en texto inventado ni se rechaza automáticamente como metadato; su elegibilidad para modelado se decide en la preparación existente.
6. La publicación conserva la tabla de rechazos y los conteos de procedencia. El verificador comprueba la conciliación y distingue `catalog_received`, `catalog_rejected`, `source_articles` (Silver aceptado) y `prepared_documents` (conjunto realmente modelado).

Si el catálogo no cambia, la auditoría permite esperar 27.754 recibidos, 1 rechazado y 27.753 metadatos aceptados. Son una expectativa de conciliación, no un resultado de la nueva carga, que todavía no se ejecutó. El número de documentos preparados se conocerá tras completar el trabajo.

## Secuencia tras integrar la corrección revisada

1. Esperar CI/despliegue correcto; consultar report de `platform-actions-first-load`. La ausencia del contenedor no debe bloquear la consulta ni el inventario.
2. Ejecutar `refresh-worker` para incorporar la corrección del adaptador en la imagen. Conservar imágenes y datos anteriores; no usar prune ni eliminar recursos ajenos.
3. Ejecutar preflight y catalog-probe. Iniciar retry con identificador nuevo, por ejemplo `platform-load-curation-retry-01`, y anterior `platform-actions-first-load`.
4. Consultar report/status. Exigir fin con código cero y comprobante; ejecutar verify, revisar temas/cobertura y activar solo la publicación verificada.
5. Confirmar sesión normal, API/gateway y frontend antes de recoger sesiones humanas. Conservar identificadores de versión, resultados agregados y evidencia de la ejecución.

Las pruebas HTTP/Delta/modelado locales verifican estas rutas de ingeniería con fixtures técnicos. No equivalen a la primera carga institucional ni a resultados de participantes. El FAA no se modifica.

## Recuperación mediante consulta de existencia

El #30 se integró en `cb546da` y su CI/despliegue `52108573098` finalizó correctamente. Las operaciones `report` (`52108958597`) y `refresh-worker` (`52109173826`) encontraron una respuesta de inspección que no fue clasificada como contenedor ausente. La comparación de mensajes de error no cubre ese comportamiento; la causa exacta del texto no se publica ni se atribuye a una versión/idioma sin evidencia.

La recuperación consulta ahora Docker con el nombre exacto generado para la ejecución y la etiqueta Compose `catalog-job`. Una consulta correcta sin coincidencias confirma ausencia; un job encontrado o un fallo de consulta conserva el error y evita continuar. No se borra ni altera el estado histórico. Una referencia heredada no válida no se pasa a Docker como argumento: se comprueba el nombre delimitado y, si existe un job, se bloquea la operación para evitar ignorarlo.

La comprobación se comparte entre status, detección de jobs activos y parada controlada. Las pruebas verifican la recuperación de un reintento con referencia antigua y conservan código de salida desconocido como null. El nuevo código todavía requiere revisión y despliegue; no demuestra que el worker haya sido reconstruido ni que se haya completado la nueva carga.
