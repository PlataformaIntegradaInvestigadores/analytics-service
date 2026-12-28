# Identidad documental del catálogo institucional

## Evidencia institucional

El PR #32 se integró en `e6a00b2`. Su despliegue `52204512012` pasó; `refresh-worker` (`52235524672`) creó la imagen `analytics-catalog-worker:e6a00b2b1234`. El preflight `52235735493` y la consulta del catálogo `52235797139` pasaron. El reintento `platform-load-curation-retry-01` arrancó en `52235848233`.

El informe `52236177976` confirmó código 1, ausencia de `completion.json`, fase `preparing_real_corpus` e `IntegrityError` al insertar en `prepared`, en `research_execution.prepare`. La tabla tiene clave primaria `document_id`. La ingesta y la exportación de la fuente preparada sí terminaron; no hay publicación final ni verificación institucional aprobada.

## Causa y corrección

La unidad de lectura de search-service es el registro identificado por `scopus_id`. La curación genérica puede producir una identidad canónica derivada del DOI. Varios registros Scopus pueden compartir DOI y conservar textos distintos; no deben colisionar en la clave de la preparación ni fusionarse silenciosamente solo por ese atributo.

La exportación institucional asigna ahora una identidad de documento estable derivada de la fuente y del identificador Scopus. Se registra la política `centinela-platform-scopus-v1` en su manifiesto y en la publicación. El DOI continúa como atributo bibliográfico; la representación anterior permanece en la columna original y en las capas de procedencia. No se inventan DOI, no se elimina la clave primaria ni se descartan filas para evitar la excepción.

La regla existente de duplicados de texto normalizado conserva su comportamiento: mantiene la primera fecha/ID de los textos exactamente repetidos. El cambio no convierte registros con DOI compartido en publicaciones científicas independientes demostradas. Los conteos deben interpretarse según su grano: registros recibidos, metadatos aceptados, rechazos y documentos incluidos por la preparación.

Los estudios históricos y publicaciones existentes no se reescriben. Una ejecución nueva produce su propio manifiesto, huella y modelos. La verificación temporal, el número de temas y las restricciones mínimas de Ridge no cambian.

## Regresión técnica

El recorrido de prueba cubre HTTP paginado, curación, preservación del original, preparación, NMF, pronóstico, XAI, publicación Delta, comprobante y verificación API. Se prueban los casos sin rechazos, con un rechazo, y con DOI compartidos bajo el protocolo 2019–2024 (ajuste hasta 2022, validación 2023, prueba 2024 y 20 temas).

Los datos de esta regresión son fixtures técnicos, con diversidad suficiente para el ajuste de 20 componentes. No se reducen los requisitos mínimos de entrenamiento para hacer pasar una prueba; un conjunto insuficiente debe seguir siendo rechazado. Esta prueba no constituye evidencia de éxito de la carga real ni de calidad científica del modelo institucional.

## Siguiente ejecución

Tras revisar, integrar y desplegar la corrección, usar `refresh-worker`, preflight y probe. Ejecutar retry con un identificador nuevo y referencia a `platform-load-curation-retry-01`. Conservar ambas ejecuciones anteriores. Exigir código cero, comprobante y verify aprobado antes de activar o declarar lista la publicación para evaluación humana.
