# Corpus de desarrollo y catálogo institucional

## Fuentes y alcance de la revisión

Se contrastó la entrega de René (`raw.zip`, ocho CSV) con su auditoría existente. Se comprobaron nuevamente SHA256 del ZIP y de articles.csv contra el inventario auditado: los originales no se alteraron. La auditoría institucional de solo lectura `52239055047` recorrió de nuevo 56 páginas de search-service el 28-12-2026 y confirmó 27.754 identificadores únicos y conteos coincidentes.

| Aspecto | Entrega de René usada como base del módulo | Catálogo institucional comprobado |
|---|---|---|
| Registros de origen | 39.951 | 27.754 |
| Fechas de origen | 1920-10-30 a 2023-01-01 | Cobertura informada 2019–2024; auditoría actual confirma esos años entre los registros que pasan curación |
| Ventana del estudio | 2000–2021, 35.794 registros de origen dentro del intervalo; cohorte inicial mostrada de 33.761 preparados | Protocolo 2019–2024; cohorte preparada aún no verificada |
| Sin resumen | 2.273 (5,69 %) | 1.047 (3,77 %) |
| Forma de acceso | Ocho CSV, con catálogos y relaciones por identificador | API paginada con artículos, nombres de afiliaciones y descriptores |
| Autores/afiliaciones | Catálogo local: 39.225 autores y 5.372 afiliaciones, con tablas de relaciones | La API de listado no entrega los mismos catálogos ni relaciones de autoría; ausencia de esos datos no significa ausencia de autores |
| DOI | 6.909 ausentes, 36 grupos repetidos, 57 repeticiones excedentes y 80 sintaxis inválidas en la auditoría inicial | La curación actual reporta un rechazo de campo obligatorio. La preparación detectó colisión de identidad; el perfil extendido cuantificará DOI ausentes/compartidos, sin suponer unicidad |
| Bandera corpus | True/False sin regla de construcción acreditada; no se usa como verdad de elegibilidad | Se conserva el valor y su tipo originales, incluido False; se cuentan estados sin inferir su significado |
| Idioma | No consta un campo de idioma en el esquema de articles.csv | No lo expone el contrato de listado revisado; no se afirma que todo esté en inglés |

La entrega más antigua de Danny, de 28.100 registros de desarrollo, es una tercera fuente histórica. No se confunde con los 39.951 de René ni con el catálogo institucional actual.

## Distribución anual

| Año | Origen René | Catálogo que pasa curación en auditoría actual |
|---|---:|---:|
| 2019 | 5.302 | 45 |
| 2020 | 5.915 | 6.188 |
| 2021 | 6.092 | 2.143 |
| 2022 | 2.972 | 7.182 |
| 2023 | 3 | 7.477 |
| 2024 | 0 | 4.718 |

La columna institucional suma 27.753 registros que pasan curación; no se confunde con los 27.754 recibidos. El inventario inicial comunicado por Danny tenía 7.478 registros de origen en 2023. Los preparados y sus exclusiones se medirán tras completar el estudio, no restando categorías que podrían solaparse.

No es una ampliación simple del corpus anterior. Las diferencias de 2019 y 2021 impiden interpretar el cambio entre entregas como crecimiento o descenso científico real. Tampoco se ha medido todavía la intersección exacta de identificadores entre ambas fuentes ni la similitud de sus temas. El número de registros no demuestra por sí solo mayor representatividad o calidad.

## Consecuencias para el componente

- Mantener fuentes/publicaciones separadas y reconstruir corpus, vocabulario, NMF, series, pronósticos y XAI para cada versión. Los nombres y tamaños de temas del corpus anterior no se trasladan como resultados del institucional.
- Conservar 2019–2022 como ajuste, 2023 como validación y 2024 como evaluación retrospectiva del protocolo institucional actual. Solo hay un año por tramo de evaluación. La salida 2025 es proyección desde el corte 2024; no se presenta como futuro del calendario actual.
- Veinte temas es la resolución técnica configurada, no prueba de optimalidad para el catálogo nuevo. Revisar soporte, estabilidad y significado de los resultados reales antes de promoverlos.
- Mantener originales Bronze, metadatos aceptados y rechazos separados; no rellenar títulos, resúmenes, DOI, idiomas ni años desconocidos. Identificar documentos preparados por fuente/scopus_id y conservar DOI como atributo.
- Separar metadatos válidos de documentos elegibles para modelado. La preparación sigue exigiendo resumen, soporte textual y controles temporales y de repetición de texto. La bandera corpus no sustituye esos controles.
- No reconstruir autores o relaciones ausentes del endpoint. Registrar la capacidad no disponible; usar denominadores del catálogo y de la cohorte correspondiente.

## Refuerzo consolidado en PR #34

Además de la identidad Scopus, la curación v2 usa la fecha normalizada al derivar el año, preserva False/None sin confundirlos y rechaza campos estructurales de tipo incorrecto. La revisión sigue conservando los originales y sus huellas.

El perfil agregado añade distribución anual, soporte textual candidato previo a deduplicación, DOI ausentes/compartidos/invalidables, repeticiones de texto, fechas concentradas en día uno, presencia de campos, bandera corpus y vocabulario de descriptores. No publica títulos, resúmenes, DOI individuales, identificadores ni términos del corpus. Se conserva con la procedencia de la ingesta y publicación y se devuelve en la verificación.

La auditoría existente sigue funcionando con imágenes antiguas. Si no tienen el módulo de perfil extendido, informa que se necesita refresh-worker para ese perfil. Las métricas extendidas del catálogo institucional siguen pendientes de ejecutarse con la revisión desplegada; no se presentan como medidas ya obtenidas.
