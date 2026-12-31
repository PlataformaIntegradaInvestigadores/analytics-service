# Calidad institucional y pronóstico verificable

## Alcance y trazabilidad

Este incremento desarrolla el plan vigente sin modificarlo. Corresponde a OE2–OE6,
IMP1–IMP2 y EVAL1: preparación de títulos/resúmenes, matrices, temas, evaluación
temporal y atribuciones. Azure: R35 (#217), R44 (#275), R43 (#271), F03 y F08;
implementación en T35.4 (#284) y T44.3 (#285), ejecución real en T43.10 (#286).
La evaluación con participantes y la validación del acceso externo siguen siendo
trabajos distintos. No se declara ninguna sesión humana realizada.

La referencia institucional activa es `platform-load-identity-retry-02`, publicación
`4c079fec45f9b8901fff7f088b4b953b199996f809c488955f971ffcbd707713`.
Su catálogo tiene 27.754 registros recibidos, 27.753 aceptados y uno rechazado;
26.674 documentos preparados y 20 temas. Estos valores son la referencia, no el
resultado de la nueva candidata. No se reutiliza el corpus de René como resultado
institucional ni se consulta otra vez search-service para este experimento.

## Corrección del diagnóstico de preprocesamiento

La ruta institucional **ya aplicaba `centinela-lexical-v2`** en
`catalog_publication.prepare`, por separado a título y resumen. El informe de
`research_execution.prepare` solo describía su última etapa NFKC. Interpretar esa
descripción como ausencia de normalización en todo el flujo era incorrecto.

Los problemas concretos son cobertura limitada de reglas, determinación del idioma
en campos separados, expresiones protegidas con guion bajo que el tokenizador
antiguo fragmentaba y trazabilidad incompleta de la cadena. La nueva política v3:

- Unifica Unicode, entidades HTML, separadores y etiquetas editoriales, conservando
  el contenido de subíndices/superíndices. No altera fórmulas mediante eliminación
  indiscriminada de números ni recorta sufijos de todas las palabras.
- Usa la evidencia conjunta de título/resumen para una indicación heurística de
  idioma. El resultado desconocido se conserva; no se inventa un idioma validado.
- Amplía equivalencias finitas auditables: estudiantes, universidades, empresas,
  células, funciones y otras variantes justificadas. Protege siglas mayúsculas y
  expresiones como `machine_learning`, `neural_network` y `sars_cov_2`.
- Registra huella de reglas, documentos modificados, indicaciones de idioma y
  transformaciones aplicadas. Audita pares que sobreviven en el vocabulario y
  términos genéricos residuales. No afirma resolver toda la morfología de un idioma.
- Mantiene el original y la identidad Scopus. No fusiona registros por compartir
  DOI ni infiere idioma o fechas ausentes. La deduplicación exacta posterior se
  vuelve a contabilizar; por eso la cohorte preparada puede cambiar.

Los títulos/resúmenes, los ejemplos y los identificadores documentales permanecen
en almacenamiento privado. Las salidas de Actions contienen agregados autorizados.
SQLite se usa como intermediario de ejecución y almacén de artefactos inertes;
las tablas analíticas publicadas y leídas por el servicio siguen siendo Delta.

## Protocolo acotado y exposición previa

`configs/protocol.quality-2019-2024.json` queda versionado antes de ejecutar la
candidata: ajuste temático 2019–2022, desarrollo 2023, diagnóstico 2024 y proyección
desde el corte hacia 2025. Tanto 2023 como 2024 ya fueron observados. **2024 no es
una nueva prueba final intacta**, y 2025 no se presenta como futuro del calendario
actual. La cobertura de 2019 y 2021 es incierta: no se corrige multiplicando conteos
ni se atribuye causalmente una caída a un cambio científico.

NMF compara k=12, 16 y 20. TF-IDF y NMF solo se ajustan con documentos hasta 2022.
Se prefieren candidatos con soporte no vacío en desarrollo; luego NPMI de 2023,
diversidad y menor k para desempatar. Se registran cobertura, tamaños, convergencia
y estabilidad por alineación húngara de ajustes reales con semillas 42, 101 y 137
(referencia NNDSVDa; repeticiones aleatorias). Todos los artefactos se conservan.
La estabilidad y la lectura contextual de términos/documentos son condiciones de
revisión científica; no se inventa un umbral universal ni se garantiza una cuota
visual de veinte nodos. Etiquetas técnicas y nombres propios requieren revisión.

Ridge se mantiene. Se comparan cuatro variantes: entradas logarítmicas con/sin
estandarización y con/sin la media de los tres rezagos; alpha 0,1/1/10/100.
La media y escala se estiman únicamente en filas anteriores al objetivo. Se
selecciona por MAE de desarrollo, sin usar errores de 2024. Se informa MAE/RMSE
frente a último valor, media móvil y deriva, sobre los mismos pares tema/año.
No se trata a veinte temas de un solo año como veinte años independientes.

Las atribuciones Ridge se calculan algebraicamente sobre log1p y las coordenadas
originales de entrada: se verifica la suma exacta incluso con escalado o media
desactivada. No son causalidad, probabilidades, intervalos ni SHAP. Se conservan
errores por tema/año, sesgo y concentración de error para diagnóstico.

## Resultado real sobre las series institucionales congeladas

Antes de reentrenar temas se ejecutó `tools.review_institutional_forecast` sobre
el informe institucional agregado con huella
`c749f4f56649d16c55c1899968b567901d95be4d03ba1d7edf0c09982a37db1e`.
Se conservaron los veinte temas y la cohorte anterior. No es el resultado del
preprocesamiento v3 ni una nueva publicación. El escalado con las cuatro entradas,
alpha 10, obtuvo MAE de desarrollo 67,7376 (referencia Ridge anterior: 73,4447).
En diagnóstico observado empeoró a 316,0133 (anterior: 278,6822).

| Método | MAE 2023, desarrollo observado | MAE 2024, diagnóstico observado |
|---|---:|---:|
| Ridge escalado seleccionado por 2023 | 67,7376 | 316,0133 |
| Último valor | 36,0000 | 131,2000 |
| Media de tres años | 112,4833 | 41,9167 |
| Deriva de tres años | 40,2000 | 259,9250 |

Son veinte pares por periodo. La selección de desarrollo recomienda último valor,
no Ridge. Elegir media móvil porque gana en 2024 reutilizaría un diagnóstico ya
observado. Se informa el resultado desfavorable y no se promueve automáticamente
el ajuste. Residuo máximo de aditividad: 8,88e-16. La evidencia reproducible local
está en `evidencias_locales/institutional-load-identity-retry-02/ridge-quality-review.json`,
fuera del repositorio. Sus resultados no demuestran precisión prospectiva.

## Una publicación candidata y una sola revisión de código

El incremento completo va en un PR hacia develop. No es necesario crear PRs para
consultar estados, obtener resultados, registrar una revisión científica, activar
o recuperar una publicación. Las protecciones de develop y las dos aprobaciones se
mantienen. El job solo admite el código revisado y desplegado.

1. Tras integrar y desplegar el PR, ejecutar `refresh-worker` una vez. No reconstruir
   en cada consulta ni borrar imágenes/volúmenes de otros servicios.
2. Ejecutar `candidate-start` con un identificador nuevo y
   `catalog_previous_run_id=platform-load-identity-retry-02`. Exige plan/protocolo
   comprobados, worker de la revisión desplegada, capacidad de lectura/escritura,
   reserva de 2 GiB y ausencia de otro job activo. Si no hay espacio, detener aquí;
   no podar Docker globalmente.
3. El worker opera sin red. Lee catálogo/baseline/configuración en solo lectura y
   escribe exclusivamente la carpeta nueva de ejecución. Reutiliza la versión de
   ingesta fijada en la publicación activa, no el HEAD más reciente del catálogo.
4. Consultar `status`/`report`, después `verify`. El recibo queda en
   `runs/<id>/completion.json`, la comparación en `quality-comparison.json` y los
   resultados en `quality-results.json`. No se cambia `.env` ni la versión activa.
5. Consultar `candidate-results` y `candidate-comparison` desde la misma pantalla
   manual de Actions. Comparar documentos compartidos, añadidos/excluidos, reglas,
   soporte, coherencia y estabilidad; revisar ejemplos privados en el servidor.
   La matriz de transiciones cuenta documentos compartidos entre cada tema de la
   referencia y cada tema candidato, sin exportar sus identificadores. Su
   denominador es el total compartido del tema de referencia, no todo el corpus.
   Los MAE entre publicaciones con definiciones temáticas distintas **no son
   directamente comparables**, aunque ambas tengan el mismo k o número de textos.
6. Registrar en Azure la decisión científica con evidencia: ambigüedades pendientes,
   lectura de documentos representativos, estabilidad, límites de cobertura y
   comparación predictiva emparejada. Si no resulta defendible, conservar baseline
   y dejar la candidata sin activar. No maquillar métricas ni ajustar 2024 como
   si siguiera siendo un conjunto nuevo.
7. Si la revisión es favorable, ejecutar `candidate-accept`, indicando
   `catalog_review_reference` (ticket/URL de esa decisión). Registra el actor de
   GitHub, la fecha y el ID de publicación. Es una decisión científica del tesista,
   no otra ronda de aprobaciones de código ni una evaluación humana ficticia.
8. Solo entonces `activate`: requiere el recibo de aceptación de esa publicación,
   respalda `.env`, recrea exclusivamente analytics y verifica salud. Ante fallo
   restaura la configuración. `rollback` conserva la recuperación operativa.
9. Verificar gateway, sesión y frontend cuando se disponga del acceso autorizado.
   El mapa, términos, denominadores, series y explicaciones se obtienen de la nueva
   publicación únicamente después de activarla. No mezclar valores de ambas.

## Criterios de cierre

Implementación: regresiones lingüísticas y temporales, publicación Delta completa,
originales/baseline intactos, reporte agregado sin documentos, XAI exacta, lint y
cobertura global mínima 90 % sin bajar umbrales/excluir código. Operación: candidata
real finalizada, recibo verificado, revisión científica documentada y activación
reversible si procede. Son estados diferentes en Azure: escribir código y aprobar
fixtures de ingeniería no equivale a ejecutar o aceptar la candidata institucional.

El plan y el manuscrito de tesis no se editan desde este incremento.
