FROM python:3.11-slim AS analytics-runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ANALYTICS_PORT=8006

RUN groupadd --gid 1000 appuser \
    && useradd --uid 1000 --gid appuser --create-home --shell /usr/sbin/nologin appuser

WORKDIR /app
COPY requirements.txt requirements-storage.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-storage.txt
COPY --chown=appuser:appuser app ./app

USER appuser
EXPOSE 8006
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"$ANALYTICS_PORT\""]

FROM analytics-runtime AS graph-worker
USER root
COPY requirements-graph.txt ./
RUN pip install --no-cache-dir -r requirements-graph.txt
COPY --chown=appuser:appuser tools/project_topic_graph.py ./tools/
USER appuser
ENTRYPOINT ["python", "-m", "tools.project_topic_graph"]

FROM analytics-runtime AS catalog-worker
USER root
COPY requirements-modeling.txt ./
RUN pip install --no-cache-dir -r requirements-modeling.txt
USER appuser
ENTRYPOINT ["python", "-m", "app.catalog_publication"]

FROM analytics-runtime AS service
