ARG OFFLINE_TOOLS
FROM ${OFFLINE_TOOLS} AS build
WORKDIR /app
ADD source.tar /app/
COPY wheels /wheels
RUN python -m venv /opt/ontology && /opt/ontology/bin/pip install --disable-pip-version-check --no-index --find-links=/wheels -r requirements.txt
COPY npm-cache /npm-cache
RUN cd frontend && npm ci --offline --cache=/npm-cache --no-audit --no-fund && npm run build && rm -rf node_modules

FROM ${OFFLINE_TOOLS}
ARG ONTOLOGY_REVISION
LABEL org.opencontainers.image.revision=${ONTOLOGY_REVISION}
ENV PATH=/opt/ontology/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 ONTOLOGY_STORAGE_ROOT=/app/data/tenants ONTOLOGY_WORKER_ENABLED=0
WORKDIR /app
COPY --from=build /opt/ontology /opt/ontology
COPY --from=build /app /app
RUN groupadd --gid 10001 ontology && useradd --uid 10001 --gid ontology --no-create-home ontology && chmod -R a+rX /app && install -d -m 0700 -o 10001 -g 10001 /app/data /app/backups
USER 10001:10001
EXPOSE 8765
CMD ["python","-m","uvicorn","backend.main:app","--http","backend.infra.http_protocol:HTTPProtocol","--host","0.0.0.0","--port","8765","--workers","4"]
