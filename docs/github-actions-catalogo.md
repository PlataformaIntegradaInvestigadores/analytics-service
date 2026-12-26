# Operaciones manuales de analytics desde GitHub Actions

## Estado y límites

Se reutiliza el workflow registrado `ci.yml`, con operaciones manuales sobre el runner `[self-hosted, staging]` existente. No se abre SSH ni se modifica la red. El repositorio es público: el FAA no se guarda en Git ni en artifacts. Se transfiere comprimido y dividido en secretos cifrados de Actions y se valida contra `configs/plan-reference.json` antes de escribirlo en analytics-config. Los valores no se imprimen. Los secretos dedicados son ANALYTICS_FAA_PART_COUNT y ANALYTICS_FAA_PART_01 a 09.

La cuenta tiene push en el repo y permitió provisionar estos secretos. Las consultas de administración de Actions y runners devolvieron HTTP 403. Por eso no se certifican desde el PC el estado del runner ni sus permisos de archivos/Docker. Se comprobarán al ejecutar preflight después de la revisión e integración.

## Revisión y disponibilidad

Este PR depende de los archivos y protocolo incorporados en el PR #22. Integrar primero #22 y después esta automatización, o revisar expresamente su conjunto. Los cambios van a develop por el proceso habitual. La tarea manual solo se programa para refs/heads/develop. Un dispatch desde otra rama no ejecuta operaciones en el servidor.

El workflow CI ya está registrado en main, que es la rama predeterminada. La operación se solicita con workflow_dispatch, ref=develop y los inputs catalog_action/catalog_run_id de esa versión. Si el formulario de Actions todavía muestra la definición antigua de main, utilizar la API de dispatch con ref develop. No trasladar el trabajo a otra rama ni quitar la condición de revisión para obtener ejecución.

El despliegue normal debe terminar antes de ejecutar la tarea. Se exige que el HEAD instalado en `/opt/centinela/analytics-service` coincida exactamente con GITHUB_SHA. No hay checkout ni escritura de código en el servidor por la tarea manual. Si no coincide, revisar el despliegue normal; el job falla sin alterar el servicio.

## Secuencia

1. `preflight`: comprueba rutas permitidas, configuración, montaje de datos/config, imagen local, disco y presencia de archivos. Si la referencia de autorización continúa PENDIENTE, ejecutar install-config y repetir preflight.
2. `install-config`: restaura el FAA desde los secretos cifrados, exige su SHA-256 y copia el protocolo institucional versionado. Guarda copias fechadas de archivos existentes y reemplaza únicamente el marcador conocido de autorización en catalog-job.env. No modifica red, imagen ni otros valores del job.
3. `preflight`: comprobar permisos y al menos 512 MiB libres como reserva operativa mínima de esta automatización, no como garantía de capacidad total. Los datos y el modelado pueden necesitar más espacio. No realiza limpieza de Docker.
4. `start`: elegir catalog_run_id nuevo, por ejemplo platform-actions-first-load. Lanza únicamente catalog-job, sin build/pull ni dependencias. Guarda el identificador del contenedor y la imagen local en analytics-config/actions-state. Rechaza ejecuciones existentes y otro job registrado aún activo. Continúa en segundo plano al terminar Actions.
5. `status`: consultar el mismo catalog_run_id. Un exit_code no es final mientras running sea true. Se informa si completion.json existe.
6. `verify`: exige job terminado con exit code cero y completion.json. Ejecuta app.catalog_verify con la imagen registrada, red deshabilitada y datos de solo lectura. Guarda verification.json en la ejecución. No sustituye las comprobaciones de login y frontend.
7. `activate`: elegir explícitamente esta operación tras revisar los resultados y temas. Vuelve a verificar, respalda `.env.bak-AAAAMMDD-HHMMSS` y cambia solo ANALYTICS_CORPUS_READ_BACKEND y ANALYTICS_LAKE_DIRECTORY. Recrea únicamente analytics-service sin dependencias. Si falla su healthcheck, restaura la configuración anterior e intenta recuperarla. La política de identity se conserva.
8. `rollback`: restaura la copia de .env asociada a esa ejecución y recrea únicamente analytics-service.

El grupo de concurrencia analytics-staging-operation coordina la tarea con el despliegue de analytics. No cancela jobs activos. Las operaciones manuales no disparan a la vez el despliegue normal del servicio. No ejecutan prune, down ni remove-orphans. La concurrencia no controla despliegues de otros repositorios.

## Inputs de API

Enviar a `/repos/PlataformaIntegradaInvestigadores/analytics-service/actions/workflows/ci.yml/dispatches`:

```json
{"ref":"develop","inputs":{"catalog_action":"preflight","catalog_run_id":"platform-actions-first-load"}}
```

Las siguientes operaciones cambian catalog_action y conservan run_id. El token usado para llamar a GitHub necesita autorización para ejecutar Actions. No introducir tokens ni contraseñas en los inputs.

## Archivos y permisos necesarios

El runner necesita Python 3.8 o posterior, git y Docker, además de lectura de la versión desplegada y escritura en analytics-config, analytics-data y el .env de analytics-service. Esos permisos no se deducen del acceso SSH concedido a Jairo; el runner puede usar otra cuenta. La imagen analytics-catalog-worker indicada en catalog-job.env debe existir localmente y tener acceso al volumen previsto. El job existente debe poder leer plan.pdf/protocol.json y escribir datos con los permisos que requiere el servicio lector. La tarea no cambia usuarios ni permisos de directorios compartidos.

## Evidencia y privacidad

Actions muestra solo resúmenes de estado e integridad. No se suben .env, secretos, documentos del corpus ni FAA a artifacts. completion.json y verification.json permanecen en el volumen institucional. No se envían correos automáticamente. Carga final, revisión de temas, acceso web y sesiones con usuarios siguen pendientes hasta comprobar la ejecución institucional.

## Verificaciones realizadas

La API acept� un workflow_dispatch con los nuevos inputs en la rama de trabajo (HTTP 204). La condici�n develop impide operaciones institucionales desde esa rama. Los secretos cifrados del FAA quedaron provisionados y se a�adieron doce pruebas locales del operador. Este resultado no comprueba a�n permisos de archivos ni acceso Docker del runner en el servidor.
