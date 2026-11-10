# AI & Data Watch: one container, one process (the scheduler lives in the app, so do not run several workers)
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    APP_ENV=production \
    DATABASE_PATH=/data/aidwatch.db \
    CONFIG_PATH=/data/config.yaml \
    FORWARDED_ALLOW_IPS=* \
    PORT=8000

WORKDIR /app

# Exact versions, so every build is the same
COPY requirements.lock .
RUN pip install -r requirements.lock

COPY aidwatch ./aidwatch
COPY templates ./templates
COPY static ./static
COPY config.yaml ./config.default.yaml

# The database and the editable config live in /data: mount a volume there
RUN useradd --system --uid 10001 --home-dir /app appuser \
    && mkdir /data && chown appuser /data
USER appuser
VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ['PORT'], timeout=4)"

# First start: copy the default config into the volume. Proxy headers are trusted because the
# container is meant to sit behind the company's HTTPS reverse proxy, not be exposed directly.
CMD ["sh", "-c", "[ -f \"$CONFIG_PATH\" ] || cp config.default.yaml \"$CONFIG_PATH\"; exec uvicorn aidwatch.main:app --host 0.0.0.0 --port \"$PORT\" --workers 1 --proxy-headers --forwarded-allow-ips \"$FORWARDED_ALLOW_IPS\""]
