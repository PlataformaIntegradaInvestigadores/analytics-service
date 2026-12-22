# Ingesta del catálogo de Centinela

El comando `python -m app.catalog --lake /ruta/persistente --approval-reference "Coordinación con Danny"` usa `ANALYTICS_CATALOG_URL` para consultar el catálogo por páginas de 500 artículos. No usa credenciales ni modifica otros servicios.

Se espera un objeto con `total`, `next_page` entero positivo o null y una lista `articles`. El nombre de la lista se configura mediante `--articles-key`. Debe confirmarse ese nombre contra la respuesta real antes de ejecutar la primera carga institucional. No se siguen enlaces arbitrarios de paginación.

La carga valida todos los registros antes de publicar un manifiesto Delta en `catalog-intake`. Conserva los artículos originales y los documentos normalizados en tablas Bronze y Silver. Las afiliaciones y temas originales se preservan dentro de los metadatos, sin reinterpretarlos como temas aprendidos. Las cargas idénticas reutilizan la publicación existente. Los cambios de conteo, ciclos, conflictos de identidad y errores HTTP interrumpen la carga.

Esta carga constituye una entrada de datos. Todavía no produce una publicación analítica con nuevos modelos y pronósticos. El catálogo de análisis activo permanece independiente. La continuación debe preparar el corpus, ejecutar el protocolo temporal aprobado, revisar el modelo temático y publicar artefactos coherentes con la nueva versión de datos. No debe apuntarse `ANALYTICS_LAKE_DIRECTORY` al archivo de intake como si contuviera resultados analíticos.

Las pruebas de HTTP usan fixtures de contrato. La conectividad y los conteos del servidor de staging necesitan comprobarse con Danny en su primera carga. La forma exacta de la lista y los campos anidados continúa pendiente de corroboración contra search-service.
