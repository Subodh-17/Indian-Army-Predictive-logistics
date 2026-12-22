# Build context: repository root (docker compose build / docker build -f backend/Dockerfile .)
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 APP_ENV=production
# libgomp1: OpenMP runtime required by LightGBM
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/* \
 && (getent group 1000 >/dev/null || groupadd --gid 1000 rendersecrets) \
 && useradd --system --uid 10001 --groups 1000 --no-create-home --shell /usr/sbin/nologin appuser
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install -r requirements.txt
COPY backend/app /app/app
COPY db /db
# trained-model artefacts + evaluation reports: read-only at run time (the model is never trained inside the API)
COPY ml/artifacts /ml/artifacts
COPY ml/reports /ml/reports
ENV DB_DIR=/db ML_DIR=/ml
# build provenance, reported by /api/health (docker build --build-arg GIT_SHA=$(git rev-parse HEAD) ...). Falls back to RENDER_GIT_COMMIT.
ARG GIT_SHA=unknown
ENV GIT_SHA=$GIT_SHA
RUN chmod -R a-w /ml /db /app
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=8 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health/ready', timeout=4).status==200 else 1)"
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --no-server-header"]
