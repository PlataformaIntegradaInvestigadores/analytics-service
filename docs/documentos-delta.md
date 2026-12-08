# Consulta de documentos sobre Delta Lake

La vista **Documentos** consulta una publicación del Lakehouse. Resuelve su
`release_id` al abrirse y conserva ese identificador para el listado, los filtros,
las sugerencias, la paginación y las fichas. El mapa y el estudio se pueden cotejar
con el mismo identificador.

- `silver_articles` aporta títulos, resúmenes, fechas y los descriptores
  originales asociados al artículo.
- `silver_articles_authors` y `bronze_authors` aportan los vínculos validados y
  los nombres que se usan para las sugerencias.
- Cada lectura resuelve las versiones de tabla declaradas en el manifiesto de
  publicación. El servicio verifica los archivos Delta y conserva en memoria un
  índice de la última publicación consultada por proceso.
- El listado usa orden estable por identificador. El conteo de descriptores
  normaliza variantes de escritura. Las fichas conservan su forma original.

## Configuración y reversión

Con `ANALYTICS_LAKE_DIRECTORY` configurado, Documentos y el diagnóstico de
calidad leen de Delta por defecto. `ANALYTICS_CORPUS_READ_BACKEND=delta` permite
exigirlo explícitamente. Las respuestas identifican el origen mediante
`X-Analytics-Corpus-Backend` y la publicación mediante `X-Analytics-Release`.
El resumen incorpora también `release_id` para que la interfaz lo conserve.

Una publicación inexistente devuelve 404. Una publicación sin las tablas Delta
requeridas devuelve 503. Si la verificación de los archivos falla, el servicio
devuelve 409. El modo Delta nunca cambia de fuente durante una consulta.

Para una reversión controlada, configure `ANALYTICS_CORPUS_READ_BACKEND=sqlite` y
`ANALYTICS_CORPUS_DATABASE`. Si se solicita una publicación específica, su huella
del corpus debe coincidir con la instantánea SQLite. La preparación offline, el
registro histórico de modelos y el catálogo transaccional de publicaciones
conservan sus contratos. El resumen Delta calcula los diagnósticos de consulta
sobre la publicación y la auditoría de ingesta conserva el resto del manifiesto.

## Reproducir el cotejo local

Desde el repositorio de `analytics-service`, con sus dependencias de desarrollo
instaladas, ejecute lo siguiente sobre el almacén privado.

```bash
python -m tools.verify_delta_documents \
  --lake ../evidencias_locales/lakehouse-linguistico-20261204 \
  --source ../evidencias_locales/corpus-real-20261118/service-corpus.sqlite \
  --plan ../F_AA_234A_Jairo_Quispe-signed.pdf
```

El verificador compara el listado completo en orden, filtros y fichas de muestra,
la distribución anual, el diagnóstico del corpus y la relación entre mapa,
términos, documentos, serie anual y explicación del pronóstico. El resultado
incluye identificadores y huellas de control. La instantánea SQLite se usa
únicamente como referencia de comparación en este comando.

Trazabilidad del plan vigente `OE2`, `OE3` e `IMP1` para almacenamiento
versionado y `R24/T24.5` para el cotejo de integración. Las pruebas de este
incremento corresponden a verificación técnica local.
