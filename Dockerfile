# NOVA production image (Render free web service, or any container host).
FROM python:3.12-slim

ENV PYTHONPATH=/app/backend PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 \
    HF_HUB_DISABLE_SYMLINKS_WARNING=1 HF_HUB_OFFLINE=1 NOVA_DATA_DIR=/tmp/nova NOVA_MODEL_DIR=/models \
    OMP_NUM_THREADS=1 ORT_DISABLE_ALL_OPTIMIZATION=0
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

# Bake the ~70 MB embedding model into the image: cold starts need no download.
RUN HF_HUB_OFFLINE=0 python -c "from fastembed import TextEmbedding; list(TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/models').embed(['warm up']))"

COPY backend backend
COPY frontend frontend
COPY sample_data sample_data
COPY scripts/nova_cli.py scripts/nova_cli.py

RUN useradd --create-home --uid 10001 nova && mkdir -p /tmp/nova && chown -R nova /tmp/nova /models
USER nova

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",\"8000\")}/healthz', timeout=4)"
# One worker: 512 MB RAM, and the in-memory vector index / rate limiter are per process.
CMD ["sh", "-c", "exec uvicorn nova.app:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*' --timeout-keep-alive 30"]
