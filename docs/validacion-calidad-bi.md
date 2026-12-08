# Calidad lingüística, publicación Delta e interpretación

La unidad de modelamiento es el artículo preparado a partir de título y resumen. La unidad del pronóstico es el conteo anual de asignaciones dominantes de un tema. La colección de origen, la cohorte preparada y el subconjunto obtenido al filtrar un tema, término y período tienen denominadores distintos. Un artículo puede contener varios términos y solo una asignación dominante en este estudio.

## Calidad y evaluación del modelo

- R35 (#217) conserva el texto de origen y los identificadores del corpus. El protocolo de la corrida incorpora la versión de política y el diccionario. La auditoría informa cambios y casos residuales por indicio de idioma. El indicio proviene del texto, así que los segmentos inglés, español e incierto representan grupos heurísticos.
- R36 (#221) contrasta los modelos publicados de 8 y 12 temas y las variantes de normalización. Los modelos históricos se recuperan por ID y huella. Su representación original se utiliza al inferir asignaciones y la coherencia común se calcula sobre una referencia compartida. Las candidatas se ajustan hasta 2015, se comparan en 2016–2018 y conservan 2019–2021 como diagnóstico retrospectivo conocido. Se fijan tres semillas y las reglas antes de calcular el diagnóstico. La estabilidad compara componentes pareados por similitud coseno. NPMI, tamaño, cobertura, asignaciones ambiguas y redundancia deben leerse juntos. Las etiquetas requieren revisar también documentos representativos y ambiguos.
- R37 (#225) deriva tablas Delta y manifiestos de un único modelo y cohorte. Las versiones previas permanecen consultables por su identificador. El mapa usa similitud coseno entre componentes NMF, con umbral de visualización. El tamaño representa volumen y la ubicación organiza el dibujo. Para un tema y período, el porcentaje de presencia es la cantidad de artículos distintos que contienen el término dividida por los artículos asignados a ese tema. El peso NMF es un coeficiente del componente temático.
- R38 (#229) evalúa Ridge y referencias temporales en pares tema–año equivalentes, con MAE y RMSE en artículos por tema–año. La contribución explicativa corresponde al cambio respecto del registro de referencia de entrenamiento en la escala log(1 + conteo). Se verifican fidelidad aditiva y sensibilidad al fondo y al historial. Los resultados expresan comportamiento retrospectivo con los datos disponibles. No hay intervalos calibrados de pronóstico ni evidencia causal.

## Evaluación de la interfaz

R39 y R40 (#232 y #236) comprueban que una persona pueda seguir desde la vista de resumen hasta mapa, términos, documentos y tendencia conservando la publicación. El contraste técnico debe cubrir respuestas vacías, filtros sin datos, publicación inexistente, falta de autenticación y falta de permisos. Para la accesibilidad se registra qué se verificó con teclado, renderización móvil, contraste, tecnología de asistencia y alternativa tabular.

## Protocolo humano para revisión de la tutora

R41 (#239). Obtener conformidad con el protocolo, perfil de participantes y tratamiento de datos antes de convocar. Usar códigos seudónimos, consentimiento y retiro voluntario. Compartir únicamente el entorno y los documentos autorizados. Mantener el listado de contactos y los consentimientos separados de las observaciones. Fijar con la tutora cantidad objetivo, criterios de inclusión y tiempos antes de abrir sesiones.

Comparar versiones con tareas equivalentes y alternar el orden, registrando la versión real y el orden de cada sesión. Usar un facilitador que lea las mismas consignas. Registrar acierto, tiempo, ayuda, abandono y error de interpretación, con una entrevista breve al final.

| Tarea | Éxito observable |
| --- | --- |
| Interpretar un nodo y el enlace a otro tema | Identifica el denominador y explica similitud del vocabulario y efecto del umbral. |
| Seleccionar un término y localizar documentos | Distingue presencia documental de peso y mantiene tema, periodo y versión. |
| Consultar producción en un año y el pronóstico siguiente | Diferencia un conteo observado de una estimación y de su referencia. |
| Leer una contribución del pronóstico | Identifica el signo y el valor de referencia, en la escala indicada. |
| Recuperar la procedencia de una cifra | Localiza la población, su período y el identificador de publicación. |

Registrar identificador seudónimo, orden, versión, tarea, resultado (correcto, parcial, incorrecto, abandono), segundos, ayudas y error categorizado. Separar observaciones faltantes de los abandonos. Reportar proporciones con numerador y denominador, dispersión del tiempo y diferencias pareadas cuando existan observaciones de ambas versiones. Analizar resultados junto con errores técnicos y documentar sus limitaciones. Una prueba automatizada o una inspección de ingeniería no constituye aceptación humana.

## Promoción y reproducción

R42 (#242). La candidata local se conserva con sus hashes de entradas y salidas y un informe de decisiones. La promoción depende de las correcciones, las comprobaciones técnicas y la evaluación humana. La prueba independiente requiere que una persona autorizada reproduzca el mismo recorrido con la publicación fijada e identifique el protocolo, la revisión y los cambios de código correspondientes.
