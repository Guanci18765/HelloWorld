# 3.14: onnxruntime (lokale Embeddings via fastembed) hat noch keine Pakete für Python 3.15
FROM python:3.14-slim-bookworm

LABEL org.opencontainers.image.title="Lebenslauf Builder" \
      org.opencontainers.image.description="ATS-optimierter Lebenslauf-Builder mit KI-Stellenanalyse und PDF-Export" \
      org.opencontainers.image.source="https://github.com/Guanci18765/HelloWorld"

ENV PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    DATA_DIR=/data \
    PORT=8080

# Chromium (für die PDF-Erzeugung) + Schriften (Roboto lokal, Montserrat kommt über Google Fonts)
COPY requirements.txt /tmp/requirements.txt
RUN apt-get update \
 && apt-get install -y --no-install-recommends libatomic1 fonts-roboto fonts-liberation \
 && pip install --no-cache-dir -r /tmp/requirements.txt \
 && playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY server.py jobs.py ai.py index.html manifest.webmanifest icon.svg ./
COPY auto/ ./auto/

VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3)" || exit 1

CMD ["python", "server.py"]
