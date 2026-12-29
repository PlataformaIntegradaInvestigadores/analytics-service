# Entrega para la última sesión de integración

## Contrato comprobado en código

Referencia de lectura `search-service@39c1d418ab2630c169d78cf5c3ef5231a20807e4`.
`ArticleViewSet.list` devuelve `total`, `articles`, `next_page`, `previous_page`. El paginador devuelve URL absoluta en `next_page`, o null. Cuando una página tiene exactamente page_size elementos, anuncia otra página aunque después esté vacía. El adaptador extrae el número de la URL y consulta únicamente el endpoint configurado. No hace solicitudes al host recibido en el enlace.

`ArticleSerializer` expone scopus_id, título, resumen, DOI, fecha, corpus, conteos, affiliations (nombres) y topics (nombres). `Article.from_json` construye topics desde authkeywords. Se conservan como palabras clave, sin equipararlos a los temas NMF. No se recibe un catálogo de autores. El adaptador no inventa autores ni relaciones. Los originales quedan en Bronze.

`ArticleService.find_all` usa SKIP/LIMIT sin ORDER BY. Solicitar una ventana sin modificaciones del catálogo durante la carga. La conciliación de total e identificadores únicos detecta pérdidas o solapamientos observables. No equivale a una transacción distribuida del catálogo.

## Antes de la sesión

Integrar los PR revisados en el orden acordado por Danny. Usar una imagen del target catalog-worker con la corrección de paginación incluida. El servicio HTTP mantiene su imagen ligera. La imagen de trabajo incorpora dependencias de modelado.

Preparar un directorio privado de configuración con `plan.pdf` (FAA vigente) y `protocol.json` (protocolo temporal explícito). El proceso no cambia por sí solo los años ni inventa registros para completar años ausentes. Seleccionar el protocolo de la publicación actual y dejar registrado el número de temas y la finalidad de la ejecución. Nuevos datos no justifican reutilizar etiquetas semánticas de otro modelo.

La ventana de ajuste de temas exige nueve años por defecto (diseño 2000–2015). El catálogo de la plataforma cubre 2019–2024, así que su protocolo debe declarar `min_topic_fit_years` (mínimo 4: tres rezagos anuales y un objetivo observado). Ejemplo de cortes: `start_year` 2019, `topic_fit_end` 2022, `validation_end` 2023, `test_end` 2024 y `min_topic_fit_years` 4. Con un único año de validación, el Ridge conjunto necesita al menos cuatro temas con documentos asignados. Todos los años del intervalo deben tener documentos preparados; un año vacío detiene la ejecución (`unobserved_year`). Con el valor por defecto el protocolo serializado no cambia, por lo que las ejecuciones anteriores conservan sus huellas.

Completar `catalog-job.env.example` con los nombres reales del servidor. El directorio persistente debe ser escribible por UID/GID 1000. El directorio de configuración se monta de solo lectura. No introducir credenciales en los archivos del repositorio.

## Ejecución del trabajo

Ejecutar desde la raíz del repo y usar la ruta del archivo env completado:

```bash
docker compose --env-file /ruta/catalog-job.env -f compose.catalog-job.yml config --quiet
docker compose --env-file /ruta/catalog-job.env -f compose.catalog-job.yml build catalog-job
docker compose --env-file /ruta/catalog-job.env -f compose.catalog-job.yml run -d catalog-job
```

Guardar el identificador de contenedor que devuelve el último comando. La ejecución continúa aunque se cierre la terminal. Consultar `docker logs IDENTIFICADOR` y `docker inspect --format '{{.State.ExitCode}}' IDENTIFICADOR`. El exit code solo es final cuando el contenedor ya está detenido. No borrar el contenedor hasta guardar sus registros.

El trabajo escribe `/data/runs/RUN_ID/completion.json` solo después de verificar la publicación. La publicación estará en `/data/runs/RUN_ID/publication`; `catalog-intake` es entrada y no debe conectarse como dashboard. Preservar el volumen entero, incluidos catalog.sqlite, objects y tables.

## Verificación y activación

Con la misma imagen y el mismo volumen, ejecutar:

```bash
docker run --rm --entrypoint python -v /RUTA_PERSISTENTE:/data IMAGEN_REVISADA -m app.catalog_verify --lake /data/runs/RUN_ID/publication
```

Esta verificación comprueba integridad, conteos por tema y contratos API offline. Guardar resultado y completion.json. Los informes contienen conteos agregados; los datos y modelos permanecen privados.

Danny configura el servicio HTTP con el volumen montado, `ANALYTICS_CORPUS_READ_BACKEND=delta` y `ANALYTICS_LAKE_DIRECTORY=/data/runs/RUN_ID/publication`. Registrar antes el valor anterior. Reiniciar/recrear mediante el despliegue habitual de Centinela. No cambiar servicios de otros estudiantes.

Con login normal, verificar URL real del frontend, gateway `/api/analytics/`, documentos, años, filtros, mapa, series, pronóstico, explicación y permisos de cuentas. Confirmar persistencia tras reinicio. La revisión temática debe preceder a la interpretación de resultados por usuarios.

## Recuperación autónoma

Si falla la carga, no cambiar la publicación activa. Revisar logs y datos; reejecutar con CATALOG_RUN_ID nuevo. La ingesta idéntica verifica y reutiliza su versión. Si cambia el corpus, se crea otra versión. No sobrescribir ejecuciones parciales ni usar los resultados de una ejecución fallida.

Si falla la nueva publicación en el servicio, restaurar el directorio anterior en la configuración y recrear el servicio. No es necesario volver a entrenar para restaurar la versión anterior. Guardar las versiones revisadas de imagen y configuración.

## Debe quedar resuelto en la sesión con Danny

- Red real, ruta persistente, permisos y capacidad disponible.
- Imagen exacta y versión del protocolo y del FAA.
- Primera carga, recepción de completion.json y verificación offline.
- URL de staging, login normal, usuarios y permisos autorizados para sesiones.
- Ruta de logs y autorización para que Jairo consulte resultados, reinicie o repita trabajos y restaure una publicación, según los permisos institucionales que Danny conceda.
- Forma de respaldar el volumen y fecha de disponibilidad de staging durante vacaciones.
- Prueba conjunta tras reinicio y restauración de configuración anterior documentada.

## Alcance de la evidencia

Las pruebas automatizadas emplean fixtures de contrato, ejecutan el modelado real y no aportan resultados científicos de la plataforma. El código del catálogo fue contrastado con el repo. La conectividad, los datos actuales y el despliegue en staging solo se confirman dentro de la red institucional. No se realizaron sesiones con personas ni se certificó aceptación humana mediante estas pruebas.

## Consulta de resultados institucionales para la tesis

La operación manual `study-results` consulta una publicación ya completada,
verificada y activada. En Actions se selecciona `catalog_action=study-results`
y el identificador de la ejecución, por ejemplo `platform-load-identity-retry-02`.
Los resultados salen como JSON agregado en el registro de la operación.

Incluye los temas ordenados por volumen, sus nombres derivados de términos NMF,
conteos, porcentajes y términos frecuentes con sus denominadores. También incluye
la cobertura anual, el protocolo efectivo, las políticas de preparación,
los candidatos temáticos realmente evaluados, la evaluación de Ridge y sus
referencias (`last_value`, `mean3`, `drift3`), las proyecciones y las atribuciones
globales. Se conserva `release_id`, `study_run_id` y `results_sha256` para que la
redacción cite la misma publicación. La presencia documental de un término y su
peso NMF son cantidades distintas; seleccionar un único candidato no demuestra
que el número de temas sea óptimo.
Cada tema indica si dispone de proyección: un componente sin documentos
asignados puede permanecer en el mapa sin tener una serie ni un pronóstico.
El informe registra esos casos, sin inventar observaciones o predicciones.

El operador usa la imagen del trabajo original y monta únicamente el módulo
revisado de consulta desde el repositorio, además de los datos en lectura. El
contenedor tiene raíz de solo lectura, red deshabilitada y `/tmp` temporal.
No necesita reconstruir el worker, repetir la carga, ajustar modelos ni activar
otra publicación. Comprueba la configuración activa y el comprobante previo;
vuelve a verificar la publicación y concilia las series antes de emitir datos.
No devuelve títulos, resúmenes, DOI individuales, identificadores de artículos,
documentos representativos, secretos ni archivos del corpus. No exporta el
informe bruto ni sus campos de autorización o identidad.

Los datos son resultados computacionales institucionales, sujetos a revisión
metodológica. Esta consulta no acredita el acceso normal por gateway, evaluación
con personas, cobertura poblacional completa ni precisión predictiva suficiente.
