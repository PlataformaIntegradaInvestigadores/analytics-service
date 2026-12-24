# Ejecución institucional de ventana corta

Configuración ejecutable en `configs/protocol.staging-2019-2024.json`, compatible con PR #19. No modifica el FAA ni sustituye los protocolos históricos. Mantiene la omisión del valor por defecto de min_topic_fit_years que preserva las identidades anteriores.

Ajuste 2019–2022, validación 2023, evaluación retrospectiva 2024 y proyección desde el corte a 2025. El número de temas se fija en 20 para conservar la resolución de exploración. No es una selección óptima por evidencia nueva. Al menos cuatro temas aportan las filas mínimas al ajuste conjunto de Ridge con una sola observación anual por tema antes de validar; no se requieren cuatro cantidades candidatas distintas. El soporte temporal continúa siendo reducido.

Los conteos del correo institucional suman 27.754 artículos. Deben conciliarse con la primera carga real. Las irregularidades de 2019 y 2021 impiden atribuir automáticamente variaciones a tendencias científicas. No ampliar fechas, rellenar años ni mezclar el catálogo con el corpus anterior sin decisión metodológica explícita. La proyección 2025 describe el horizonte posterior al corte 2024; no es una proyección del próximo año calendario actual.

PR #20 habilita lectura para cuentas autenticadas en staging. No concede permisos de procesamiento por HTTP y no elimina la validación de identity.

## Primera carga desde la red autorizada

1. Cambiar la contraseña temporal al primer ingreso interactivo. Mantenerla fuera de scripts, repositorios e informes.
2. Comprobar `df -h /`, las rutas autorizadas analytics y la imagen configurada en catalog-job.env. No limpiar recursos ajenos.
3. Copiar este JSON como `/opt/centinela/analytics-config/protocol.json` y el FAA vigente como `plan.pdf`. Conservar copias anteriores de estos archivos si existen.
4. Sustituir la referencia pendiente de catalog-job.env por la autorización del correo de Danny. Confirmar `CATALOG_RUN_ID` y usar otro identificador si ya existe el directorio de esa ejecución.
5. Ejecutar los comandos indicados por Danny como líneas separadas, validar Compose y lanzar catalog-job en segundo plano. Guardar el identificador del contenedor y sus logs.
6. Esperar su terminación, exigir exit code 0 y completion.json. Ejecutar catalog_verify con la misma imagen y volumen, y conservar su salida.
7. Respaldar el `.env` de analytics antes de cambiar la publicación. Mantener ANALYTICS_IDENTITY_ACCESS_POLICY=authenticated y la configuración de identity existente. Cambiar únicamente las variables necesarias de lectura Delta.
8. Recrear solo el servicio de analytics desde su propio directorio. Comprobar login, conteos, filtros, ordenación, temas, pronóstico y explicaciones. Si falla, restaurar el .env respaldado y recrear analytics.
9. Guardar versión de código, imagen, protocolo, FAA y publicación. Preparar para Danny completion.json, verificación y resumen sin secretos. El envío requiere la autorización del usuario.

La URL del frontend está sin completar en el correo. Identificarla en configuración autorizada o solicitarla a Danny. El puerto SSH debe ser accesible desde la red universitaria o una VPN institucional autorizada. Una conexión fallida no permite comprobar autenticación, cambiar contraseña ni iniciar la carga.
