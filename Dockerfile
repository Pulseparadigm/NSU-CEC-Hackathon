# NRW Command platform - API + operator UI
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOST=0.0.0.0 \
    PORT=8000 \
    DATA_DIR=/app/Data_Pack \
    DB_PATH=/data/platform.db \
    LOG_LEVEL=INFO

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

# non-root runtime user; SQLite lives in /data (a named volume in compose)
RUN useradd --create-home --uid 10001 app && mkdir -p /data && chown app:app /data

COPY app ./app
COPY run.py .
# Data_Pack is baked in so the image runs standalone; compose also mounts it read-only.
COPY Data_Pack ./Data_Pack

USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
  CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT', '8000'), timeout=2).status == 200 else 1)"

# host and port come from the HOST / PORT environment variables (default 0.0.0.0:8000), so hosts such as Render can set PORT
CMD ["python", "run.py"]
