# Centinela Analytics Service

Backend of the component *Explanatory and predictive analytics for academic
decision-making* in Centinela V3. The local data foundation implements curation,
quality reports, versioned SQLite snapshots, temporal partitions, series from
provided topic assignments, historical features, reference forecasts and rolling
evaluation. It also provides read-only software/environment audits and reference
run restoration/replay. The status endpoint reports `data-foundation`.

The local workflow also validates explicit CSV/JSONL exports, versions declared
topic catalogs, compares reference methods on common temporal origins, and stores
immutable experiment artifacts with lineage and software provenance. Paginated
queries and observed/forecast projections prepare the existing frontend's data
contract; XAI responses explicitly remain pending/unavailable.

The received corpus exports are available for development. A deployed Data
Lakehouse, fitted topic/predictive models, XAI and identity/gateway integration
remain pending. The existing Angular frontend includes a documentary explorer
and preparation UI. Controlled test fixtures are explicitly synthetic and do
not constitute empirical thesis results.

## Planned scope

ETL/ELT with data lineage, topic discovery, time-series construction, topic
forecasting, local/global explainability, reproducible technical evaluation
and the API consumed by `centinela-front`.

## Layout

```
app/
  api/          HTTP adapter (routes, health)
  application/  use cases
  domain/       business rules, no framework imports
  data/         local SQLite snapshots and reference runs
  schemas/      Pydantic models of the public API
  core/         settings, input limits, JSON decoding and software provenance
  audit.py      read-only inventory, manifest, schema and replay commands
  imports.py    read-only bounded CSV/JSONL export inspection
  experiments.py local artifact save/query/replay commands
tests/
```

Dependencies point inward: `api` and `data` depend on `application`/`domain`,
never the reverse. External source adapters and final analytical storage are
pending; the existing Neo4j/MongoDB services are not replaced by local SQLite.

## Run locally

Python 3.11 is the deployment and CI target (same as the other services).

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt   # Windows: .venv\Scripts\python.exe
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8006
```

Use `GET /health`, `GET /api/v1/status` and `/docs`.

Settings use the `ANALYTICS_` prefix and an optional `.env` (copy
`.env.example`). Example files contain no credentials.

## Local analytical API and evidence

The following POST operations are enabled only when
`ANALYTICS_ENVIRONMENT=local`:

```text
/api/v1/datasets/curate
/api/v1/datasets/split
/api/v1/series/build
/api/v1/forecasts/features
/api/v1/forecasts/reference
/api/v1/evaluations/backtest
/api/v1/topics/catalog
/api/v1/series/from-catalog
/api/v1/evaluations/compare
/api/v1/experiments
```

Local GET operations expose `/datasets/dictionary`, `/dashboard/contract`,
`/experiments`, `/experiments/{id}`, `/experiments/{id}/explanation` and
`/experiments/{id}/dashboard`, under `/api/v1`. Experiment storage requires an
explicit server-side `ANALYTICS_ARTIFACT_DATABASE` path. No database path is
accepted from HTTP clients. Keep databases outside the repository and only use
loopback while identity integration remains pending.

OpenAPI describes inputs, outputs and errors. HTTP bodies and CLI input files
are limited to 8 MiB by default; HTTP limits can be configured with
`ANALYTICS_MAX_REQUEST_BYTES`. Unknown coverage remains null; complete coverage
is a caller declaration rather than an independently verified corpus property.

```bash
python -X utf8 -m app.cli series --input tests/fixtures/synthetic_series.json
python -X utf8 -m app.audit environment
python -X utf8 -m app.audit inventory
python -X utf8 -m app.audit schema --public-base-path /api/analytics
```

See [local operations and reproduction](docs/operacion-reproducible.md),
[architecture diagnosis](docs/diagnostico-arquitectura.md) and
[provided-literature review](docs/revision-literatura.md).

See [aggregate quality and immutable development preparation](docs/calidad-preparacion.md)
for typed corpus diagnostics, compact previews and server-managed workset creation.
See [analytical workflow, examples and backlog mapping](docs/flujo-analitico-local.md)
for exact limits, implemented/pending scope and manual Git Bash/VS Code/Azure steps.
The [Centinela development corpus adapter](docs/corpus-desarrollo.md) handles the
three received CSVs through streaming, atomic local snapshots, relationship checks
and descriptive multi-label counts. Original CSVs and generated databases stay
outside this repository. Temporal precision, coverage and academic-use permission
remain subject to clarification; this adapter does not train models.
The [document preparation and query workflow](docs/preparacion-documental.md)
adds immutable development working sets, Unicode text preparation, document and
descriptor queries, candidate protocols and structural checks of supplied topic
outputs. It preserves pending training authorization and temporal limitations.
The dated environment/inventory JSON files in `docs/` record a specific local
inspection; their platform and dependency versions are not universal defaults.

## Container

```bash
docker network create centinela-net || true
docker compose up -d --build
```

Compose binds to `127.0.0.1:8006`, joins `centinela-net` with the alias
`analytics-service`, runs as non-root with a read-only filesystem.
Compose defaults to the `local` environment. A deployment owner must explicitly
set `ANALYTICS_ENVIRONMENT=staging` or `production` until remote analytical access
has been integrated with Centinela identity. Container/deployment verification
requires the actual shared environment.

## Gateway

Public prefix: `/api/analytics/` -> `analytics-service:8006/api/v1/`.
Health: `/api/analytics/health`. Configured in `gateway-service`.

## Research corpus

The authorized eight-table research delivery has a separate immutable importer:
`python -m app.research ingest --help`. See
[research corpus preparation](docs/corpus-investigacion.md) for its exact contract,
provenance, source-preservation rules and current integration limits. It preserves
the earlier development-corpus importer and does not train models during ingestion.

The [empirical review of forecasting, topics and quality](docs/revision-empirica-prioridades.md)
adds a non-destructive, reproducible review of the first research study. It records
prior test exposure, compares 15 annual forecasting candidates and five topic
designs, and preserves pending owner/human decisions. Aggregate results are
available locally at `GET /api/v1/study/review` when `ANALYTICS_REVIEW_DATABASE`
points to a completed, verified review.

## Quality

```bash
python -m ruff check .
python -m black --check .
python -m pytest --cov=app --cov-report=term-missing
```

Coverage (line + branch) must stay at or above 90 %. CI also validates
`docker compose config` and builds the image.

## Workflow

`feature/*` and `chore/*` -> `develop` -> `main`, via PR with 2 approvals and
code-owner review. Merging to `develop` deploys to staging; production
deploys on push to `main`.


## Lakehouse local de investigaciÃ³n

El escritor de `app.layer` publica tablas Delta Lake con delta-rs y PyArrow.
Bronze conserva los ocho CSV originales como objetos con SHA-256 y sus filas
en tablas. Silver conserva los artÃ­culos, las relaciones vÃ¡lidas distintas, los
documentos preparados con tÃ­tulos y resÃºmenes y las asignaciones del estudio.
Gold conserva series anuales, comparaciones temÃ¡ticas y pronÃ³sticos del estudio
versionado. Los informes, modelos y protocolos se identifican por hash.

```mermaid
flowchart LR
    CSV["Ocho CSV autorizados"] --> B["Bronze · registros y originales"]
    B --> S["Silver · artículos, preparación y vínculos válidos"]
    S --> T["Estudio versionado · NMF y pronóstico"]
    T --> G["Gold · series, comparaciones y XAI"]
    B --> C["SQLite · publicación atómica"]
    S --> C
    G --> C
    T --> C
    C --> L["Lectura por release_id"]
    L --> N["Neo4j privado · tema, artículo y afiliación"]
    L --> A["Contrato de consulta del servicio analítico"]
```

La base Parquet anterior permite comparar la totalidad de los datos publicados.
Delta añade versiones consultables por tabla. SQLite coordina las versiones que
el lector debe abrir en conjunto y funciona con un único escritor en este equipo.
La consulta por relaciones en Neo4j se contrasta con Silver y Gold. PostgreSQL
sería una alternativa para el catálogo si aparecieran varios escritores o
instancias que requieran un servicio compartido. MongoDB no interviene en estos
contratos tabulares. La decisión sobre el volumen institucional corresponde a
la futura integración de todo el componente.

Cada tabla tiene su propio registro Delta. SQLite publica en una transacciÃ³n
el manifiesto que fija las versiones de todas las tablas y los artefactos del
estudio. Los lectores abren un `release_id` confirmado y conservan acceso a
publicaciones Parquet anteriores. Un Ãºnico escritor local usa el bloqueo del
catÃ¡logo. Un fallo puede dejar una versiÃ³n fÃ­sica sin publicar, que ningÃºn
lector selecciona por su cuenta. Conservar el catÃ¡logo, `tables/` con todo el
historial Delta y `objects/` juntos. Las copias de seguridad se toman con el
escritor detenido o sobre una instantÃ¡nea consistente del volumen. Evitar
`VACUUM` mientras las versiones puedan estar referenciadas por el catÃ¡logo.

Desde la raÃ­z de este servicio, con Python 3.11 y las dependencias de
`requirements-dev.txt` (o `requirements.txt` y `requirements-storage.txt` para
publicar), designar un directorio privado en disco local que persista entre
ejecuciones. Ejemplo en Git Bash para la estructura de trabajo de TESIS:

```bash
EV=../evidencias_locales
LAKE="$EV/lakehouse-local-20261129"
PLAN=../F_AA_234A_Jairo_Quispe-signed.pdf
STUDY="$EV/research-study-20261119-v2"
APPROVAL=$(python -c 'import json,sys;print(json.load(open(sys.argv[1], encoding="utf-8"))["approval_reference"])' "$STUDY/protocol.json")

python -m app.layer stage-corpus --source-directory ../corpus/raw \
  --store "$LAKE" --approval-reference "$APPROVAL"
PARENT=()
if [ -f "$LAKE/catalog.sqlite" ]; then
  PARENT=(--expected-parent "$(python -c 'from app.data.layers import LayerStore;import sys;print(LayerStore(sys.argv[1]).release()["release_id"])' "$LAKE")")
fi
python -m app.layer materialize "${PARENT[@]}" --source-directory ../corpus/raw \
  --corpus "$EV/corpus-real-20261118/service-corpus.sqlite" \
  --study-directory "$STUDY" --review-directory "$EV/research-review-20261120" \
  --plan "$PLAN" --store "$LAKE"
python -m app.layer verify --store "$LAKE"
python -m tools.verify_lakehouse --store "$LAKE" \
  --baseline "$EV/research-layers-20261120" --raw ../corpus/raw --plan "$PLAN"
```

En un catÃ¡logo con historial, proporcionar `--expected-parent ID_ACTUAL` al
escritor para una publicaciÃ³n posterior. El catÃ¡logo independiente de entrada
estÃ¡ en `$LAKE/intake` y tiene su propio identificador padre. Para una entrega
nueva usar sus ocho archivos y su propia referencia de autorizaciÃ³n. La
recepciÃ³n valida contratos y relaciones antes de cualquier entrenamiento. La
publicaciÃ³n analÃ­tica posterior requiere estudio y revisiÃ³n compatibles con
esa instantÃ¡nea. El indicador histÃ³rico `corpus` no determina elegibilidad.
Los conteos de Scopus y las relaciones disponibles localmente tienen alcances
distintos. Las palabras clave de origen se conservan por separado de los temas
NMF. El aÃ±o de publicaciÃ³n permite el anÃ¡lisis retrospectivo. La cobertura y la
fecha histÃ³rica de indexaciÃ³n siguen inciertas.

### ProyecciÃ³n Neo4j privada

La proyecciÃ³n reproduce tema NMF â†’ artÃ­culo asignado â†’ afiliaciÃ³n presente en
el catÃ¡logo local. Identifica modelo, aÃ±o y publicaciÃ³n. Los conteos usan
artÃ­culos distintos por tema y afiliaciÃ³n; un artÃ­culo con varias afiliaciones
contribuye a cada una. La similitud coseno, el pronÃ³stico y XAI conservan sus
cÃ¡lculos en el componente. El proceso comprueba las relaciones y los agregados
contra Delta antes de habilitar las consultas.

El archivo Compose dedicado crea Ãºnicamente el grafo local y su trabajador.
Neo4j funciona en un espacio de red aislado, sin puertos publicados ni acceso
a las bases de la plataforma. El trabajador comparte ese espacio, monta el
lakehouse en lectura y utiliza un volumen privado de Neo4j. Utilizar el
`release_id` de la verificaciÃ³n anterior. Desde Git Bash en Windows:

```bash
export LAKE_LOCAL_DIRECTORY="$(cygpath -am "$LAKE")"
RELEASE=$(python -c 'from app.data.layers import LayerStore;import sys;print(LayerStore(sys.argv[1]).release()["release_id"])' "$LAKE")
docker compose -f compose.lake-graph.yml build worker
docker compose -f compose.lake-graph.yml up -d --wait graph
docker compose -f compose.lake-graph.yml run --rm worker build --release "$RELEASE"
docker compose -f compose.lake-graph.yml run --rm worker explore --release "$RELEASE" --topic topic-0 --year 2018 --limit 5
docker compose -f compose.lake-graph.yml stop graph
```

En Linux se puede obtener la ruta absoluta con `realpath "$LAKE"`. El servicio
API funciona independientemente de Neo4j. En esta etapa se verifica el
almacenamiento en local. La integraciÃ³n institucional del componente y las
sesiones con participantes se coordinan cuando exista autorizaciÃ³n.
## Incremento de calidad institucional

El procedimiento para reconstruir una candidata independiente, revisar la
normalización, comparar Ridge y conservar la publicación activa se describe en
[Calidad institucional y pronóstico](docs/calidad-institucional-pronostico.md).
Las operaciones manuales `candidate-start`, `candidate-results`,
`candidate-comparison` y `candidate-accept` forman parte de la misma revisión de
código. No requieren PRs adicionales por ejecución. La activación exige una
decisión científica registrada; 2024 conserva su condición de diagnóstico ya
observado.
