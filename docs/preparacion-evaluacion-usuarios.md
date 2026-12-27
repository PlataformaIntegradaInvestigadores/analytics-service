# Preparación de evaluación con participantes

Trazabilidad: OE2 y OE6 del FAA vigente, y R41 como referencia de seguimiento ya utilizada. No se modifica el plan ni se declara actualizado el estado del Board desde este documento. La huella del FAA se conserva en `configs/plan-reference.json`.

El protocolo propuesto está en `configs/user-evaluation-readiness.json`: seis tareas de exploración, comprensión, mapa, pronóstico, explicación y documentos. Incluye criterios observables, instrucciones uniformes, medidas, privacidad y restricciones de inferencia. Es una rúbrica ad hoc pendiente de revisión de Lorena; no se presenta como SUS ni como instrumento psicométrico validado.

## Trabajo preparado sin staging

Desde la raíz del repositorio, con el entorno Python del proyecto:

```bash
python tools/prepare_user_study.py --output ../evidencias_locales/preparacion-usuarios
```

Se crea un directorio nuevo fuera del repositorio público, con protocolo, manifiesto y CSV que contiene solo encabezados compatibles con `python -m app.evaluation`. No hay participantes ni respuestas inventadas. El generador rechaza sobreescritura y salida dentro del repositorio. Cuando exista la publicación verificada, se puede preparar otro paquete con `--release-id` y su SHA256 real; introducir el identificador no certifica las otras condiciones.

## Condiciones antes de recoger respuestas

- Acordar con Lorena instrumento, selección y número de participantes, reglas de ayuda/abandono y tratamiento de incidencias. Registrar su revisión real; no inferir aprobación de reuniones anteriores.
- Verificar publicación institucional, guardar release_id y ejecución asociada, comprobar acceso con sesión normal y recorrido funcional. Registrar el dispositivo, fecha y contexto de cada sesión en notas privadas.
- Obtener consentimiento con las condiciones institucionales aplicables. Aclarar voluntariedad, retiro y uso académico; no almacenar la identidad con las respuestas. Definir custodia, plazo y eliminación antes de recoger datos. No grabar sin autorización específica.
- Ejecutar el mismo guion. Si cambia publicación o interfaz durante las sesiones, registrar la diferencia y separar los resultados por versión en lugar de mezclarlos.

## Registro y análisis

El CSV usa `participant_id,task_id,success,seconds,comprehension,actionability`. Usar identificadores seudónimos y T01–T06. No introducir correos, contraseñas ni nombres. Valores ausentes quedan vacíos y se conservan sus denominadores. Las ayudas e incidentes se anotan aparte; no se convierten en éxito.

El analizador existente rechaza archivos sin observaciones, pares participante/tarea repetidos y valores inválidos. Produce conteos, medias, medianas, rangos y faltantes, con huella del archivo de entrada. Solo ejecutarlo tras recoger sesiones reales:

```bash
python -m app.evaluation /ruta/privada/responses.csv /ruta/privada/results.json
```

Estos resultados respaldan usabilidad/comprensión/accionabilidad observadas en los participantes estudiados. No sustituyen métricas técnicas, no prueban causalidad y no se generalizan automáticamente a toda la población. La validación funcional local y las pruebas automatizadas del generador son evidencia de ingeniería, no sesiones humanas.
