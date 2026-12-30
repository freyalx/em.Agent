FROM node:22-slim AS frontend-builder
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS backend-runtime
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HUB_OFFLINE=1 \
    LITELLM_LOCAL_MODEL_COST_MAP=True \
    MEM0_TELEMETRY=False \
    ANONYMIZED_TELEMETRY=False
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 libstdc++6 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 --user-group emagent \
    && install -d -o emagent -g emagent /app/logs /var/lib/em-agent/files

# The API and simulation SDK require different versions of shared libraries.
COPY backend/requirements*.txt backend/constraints-*-linux.txt backend/
RUN python -m venv /opt/em-agent/api \
    && /opt/em-agent/api/bin/python -m pip install \
        -r backend/requirements-competition.txt -c backend/constraints-api-linux.txt \
    && /opt/em-agent/api/bin/python -m pip check
RUN python -m venv /opt/em-agent/society \
    && /opt/em-agent/society/bin/python -m pip install \
        agentsociety2==2.9.3 -c backend/constraints-society-linux.txt \
    && /opt/em-agent/society/bin/python -m pip check

ENV PATH="/opt/em-agent/api/bin:${PATH}" \
    EM_ENGINE=agentsociety \
    EM_SOCIETY_PYTHON=/opt/em-agent/society/bin/python \
    EM_ORCHESTRATOR=openjiuwen \
    EM_LLM_PROVIDER=offline \
    EM_STORAGE=/var/lib/em-agent/files
COPY backend/ backend/
COPY ecosystem_assets/ ecosystem_assets/
COPY examples/ examples/
COPY alembic.ini ./
COPY --chmod=755 scripts/docker-entrypoint.sh scripts/docker-entrypoint.sh
USER emagent
RUN "$EM_SOCIETY_PYTHON" -I -X utf8 backend/app/integrations/agentsociety/business_runner.py --check
EXPOSE 8000
ENTRYPOINT ["/app/scripts/docker-entrypoint.sh"]

FROM nginx:1.27-alpine AS web-runtime
COPY --from=frontend-builder /build/frontend/dist/ /usr/share/nginx/html/
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
