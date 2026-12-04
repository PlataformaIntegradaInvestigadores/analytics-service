# Calidad lingüística y publicación analítica

Tareas FAA y Azure: T08.4/T08.5, T10.8/T11.4, T23.4, T19.5 y T30.5.
El experimento utiliza el snapshot autorizado y reproduce la cohorte histórica
a partir de títulos y resúmenes. La fuente original permanece disponible.
2019–2021 se usa como diagnóstico observado.

## Diseño

- La política elimina etiquetas de subíndices y superíndices, preserva su contenido,
  distingue el token léxico INF y aplica reglas de lematización acotadas solo cuando
  la evidencia heurística del idioma supera el umbral de la política. El idioma
  heurístico no sustituye un metadato validado. Los acrónimos y los nombres
  protegidos se conservan.
- Referencia 8; candidatos corregidos 8, 10 y 12. Se registran tres semillas y
  alineaciones entre ajustes. La comparación usa las mismas particiones y una
  referencia común de coocurrencias. Los candidatos pasan puertas de cobertura,
  coherencia, redundancia, estabilidad y soporte. La ficha privada registra
  ejemplos y transiciones para revisar si la separación resulta interpretable.
- El pronóstico se compara por los mismos pares tema/año. Las atribuciones exactas
  se comprueban en escala logarítmica y se contrastan por historia, fondo y ajuste.
- Los registros con títulos, resúmenes, identificadores de auditoría o corpus
  permanecen en la carpeta privada de evidencias, fuera del repositorio.

## Resultado local del 4 de diciembre de 2026

La cohorte conservó 33.761 documentos. En la validación 2016–2018 (10.351
documentos), la configuración corregida de 12 temas obtuvo NPMI común de
0,2700 frente a 0,2373 en la referencia de 8. La cobertura permaneció en
100 %, la redundancia observada entre los términos principales pasó de
3 a 1 y la menor similitud media emparejada entre semillas fue 0,8973.
La revisión técnica de títulos distingue ingeniería de sistemas de salud
pública y desarrollo social dentro del tema dominante de referencia. Las
etiquetas son interpretaciones técnicas provisionales.

Ridge obtuvo MAE 58,56 frente a 82,72 de último valor en validación. En el
diagnóstico retrospectivo, Ridge obtuvo 82,33 y último valor 55,08.
La deriva sobre tres rezagos obtuvo MAE 37,75 en validación y 51,88 en
diagnóstico. En diagnóstico su RMSE fue 94,95 frente a 88,55 de último
valor. Se conserva Ridge como comparación explicable y se documenta
el desempeño de las referencias. La publicación local no promueve un
predictor institucional ni acredita una prueba final independiente.

Se publicó en un catálogo Delta local separado una versión con 19 tablas,
incluido el índice de presencia de términos. La publicación histórica
queda disponible en ese catálogo y se comprobó su integridad por ID.
Las pruebas con participantes y el cotejo del nuevo frontend pertenecen al
incremento posterior.

## Ejecución local

Desde la raíz del repositorio:

```bash
python -m app.linguistic_study \
  --corpus "$SNAPSHOT" --baseline-sqlite "$MODELOS_BASE" \
  --baseline-release "$RELEASE_BASE" --baseline-model-id "$MODELO_BASE" \
  --protocol "$PROTOCOLO" --output "$EVIDENCIA_NUEVA" --workers 4
```

Revisar los documentos representativos y ambiguos y preparar el juicio técnico
para esa corrida y modelo. La publicación local requiere una decisión registrada
con `decision=publish_local`, `model_id`, `run_id` y `topics_reviewed`.

```bash
python -m app.linguistic_release \
  --reference "$LAKEHOUSE_BASE" --experiment "$EVIDENCIA_NUEVA" \
  --output "$LAKEHOUSE_CANDIDATO" --plan "$FAA" --semantic-review "$REVISION"

python -m tools.verify_linguistic_release \
  --archive "$LAKEHOUSE_CANDIDATO" --previous "$RELEASE_BASE" --current "$RELEASE_NUEVA"
```

El comando crea una copia privada del catálogo Delta para la candidata y verifica
el padre y la revisión por identificador. La integración con el frontend y la
activación en el entorno objetivo se registran en T24.5 y T30.5.

## Contrato de lectura

- `GET /api/v1/topic-map/terms` recibe `release_id`, `topic_id` y años opcionales.
  Expone presencia documental, denominador y peso NMF en campos distintos.
- `GET /api/v1/topic-map/documents` conserva el orden cronológico por defecto.
  Con `term` filtra por el mismo token del ranking. Con `representative=true`
  ordena por peso dominante relativo descendente e identificador ascendente.
- El ranking calcula documentos únicos con el token de la representación del
  modelo. El fragmento del resumen se obtiene del campo original.
