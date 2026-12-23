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


## Exploración temática y pronóstico verificable

### R36 y R38 · Modelos y criterios de lectura

La cohorte conserva 33.761 artículos preparados. Ajuste temático hasta 2015,
selección en 2016–2018 y diagnóstico previamente observado en 2019–2021.
La referencia congelada de 10 temas obtuvo NPMI común 0,2896. Las variantes
de 16, 18 y 20 obtuvieron 0,2820, 0,2829 y 0,2956. La candidata de 20
mantuvo cobertura de validación de 100 %, similitud mínima media entre
semillas de 0,939 y al menos 70 documentos por tema en esa partición.

La inspección técnica encontró una separación aprovechable entre
tecnologías educativas, control e ingeniería y desarrollo social. También
se distinguen ecología forestal y carbono, conservación insular y agua y
suelos. Persisten cruces entre temas de taxonomía y física de partículas.
Las etiquetas inglesas se apoyan en términos y títulos representativos y
son provisionales hasta contar con revisión independiente.

`tools.verify_forecast_increment` reproduce 15 configuraciones y guarda,
por publicación, sus pares tema–año, MAE, RMSE, sesgo, error absoluto,
desglose por tema y año, orden de selección y huella de la estimación de
2022. En cada año solo usa observaciones anteriores. La deriva seleccionada
por 2016–2018 obtuvo MAE 41,58 y 60,38 en la publicación de diez temas, y
22,79 y 32,67 en la candidata de veinte. Para Ridge reescalado con alfa 1
fueron 46,27 y 75,97, y 25,95 y 41,25, respectivamente. Los errores de
publicaciones con diferentes números de temas corresponden a unidades
distintas de agregación. La comparación válida se realiza dentro de la
misma publicación.

### R31, R39 y R40 · Del tema al documento

El mapa muestra solo los enlaces del nodo activo en la tabla de relaciones
y recupera la red al limpiar la selección. El vocabulario pasa primero por
los pesos positivos del componente NMF, con un máximo de 30 candidatos para
acotar el trabajo y mantener legibilidad. El ranking se ordena por
presencia real en los artículos asignados al tema dentro del período.
La vista inicial destaca términos presentes en al menos el 5 % y permite
mostrar todos los que tengan soporte, en bloques de diez. El peso NMF se
conserva en el contrato técnico y se distingue de la proporción documental.
La ficha de detalle conserva artículo, tema, término, período y publicación
al volver al mapa. Esa trazabilidad justifica mantener Documentos en el
recorrido del estudio.

### R43 y R44 · Contrato de ingesta y corte de 2022

La entrada mínima es un identificador bibliográfico estable, fecha de
publicación, título y resumen. Se admite DOI cuando exista. Antes de cargar,
registrar fuente, autorización de uso, fecha de extracción, criterio de
inclusión, precisión de fechas, cobertura por mes y año, valores ausentes y
duplicados. Conciliar por identificador y por DOI normalizado cuando ambos
existan. Los casos en conflicto quedan en un reporte explícito. Aplicar el
mismo procedimiento de preparación de la cohorte histórica y probar una
publicación separada con la huella de la fuente. El catálogo disponible
contiene 2.972 registros de 2022, 2.895 con resumen, con caída de cobertura
durante el segundo semestre. La fecha de corte requiere confirmación.

El reporte de congelación fija la publicación, ID de modelo temático,
huella de series, corte, pronósticos, referencia y huella del artefacto.
Antes de evaluar 2022 se debe justificar que su universo de inclusión y
su cobertura son comparables. Tras deduplicar el año completo, aplicar el
modelo previamente ajustado y contrastar sus conteos con las proyecciones
congeladas. Si la cobertura queda sin confirmar, reportar sensibilidad
y evitar interpretar la diferencia como error sobre el año completo.
El acceso y la ingestión institucional están pendientes.

### R41 · Instrumento propuesto para el recorrido actualizado

| Tarea para el participante | Evidencia de éxito |
| --- | --- |
| Identificar un conteo de la serie y una proyección para el año siguiente | Identifica año, corte, método y naturaleza observada o proyectada. |
| Buscar un tema con una palabra incompleta o mal escrita | Usa una sugerencia pertinente y llega al tema correcto. |
| Comprobar qué artículos respaldan el porcentaje de un término | Interpreta el denominador, abre una ficha y vuelve al mismo contexto. |

Registrar versión, resultado correcto/parcial/incorrecto/abandono, tiempo
desde la consigna, ayudas, error de interpretación y respuesta sobre uso
práctico. Revisar el instrumento con la tutora antes de convocar y procesar
resultados reales con el criterio de R33. Registrar explícitamente los
datos faltantes de cada sesión. Este instrumento todavía no aporta
resultados de participantes.
