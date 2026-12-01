FROM python:3.12-slim-bookworm

LABEL org.opencontainers.image.title="Lebenslauf Builder" \
      org.opencontainers.image.description="ATS-optimierter Lebenslauf-Builder mit KI-Stellenanalyse und PDF-Export" \
      org.opencontainers.image.source="https://github.com/Guanci18765/HelloWorld"

ENV PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    DATA_DIR=/data \
    PORT=8080

# Chromium (für die PDF-Erzeugung) + Schriften, damit das PDF auch ohne Internet gleich aussieht
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
 && playwright install --with-deps chromium \
 && apt-get update \
 && apt-get install -y --no-install-recommends fonts-roboto fonts-montserrat fonts-liberation \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY server.py jobs.py ai.py index.html manifest.webmanifest icon.svg ./

VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3)" || exit 1

CMD ["python", "server.py"]
