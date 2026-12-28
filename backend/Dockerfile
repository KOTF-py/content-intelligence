FROM python:3.11-slim@sha256:a3ab0b966bc4e91546a033e22093cb840908979487a9fc0e6e38295747e49ac0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
# Celery console scripts must still resolve deferred task imports in worker processes.
ENV PYTHONPATH=/app
ARG CSIP_PDF_OCR_ENABLED=false
ARG CSIP_CPU_ONLY=false

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev curl && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-ocr.txt constraints-linux.txt requirements-cpu.txt ./
RUN if [ "$CSIP_CPU_ONLY" = "true" ]; then set -- -r requirements-cpu.txt; else set --; fi && \
    pip install --no-cache-dir -c constraints-linux.txt -r requirements.txt "$@" && pip check
RUN case "$CSIP_PDF_OCR_ENABLED" in \
      true) apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && \
            rm -rf /var/lib/apt/lists/* && \
            pip install --no-cache-dir -c constraints-linux.txt -r requirements-ocr.txt && pip check ;; \
      false) ;; \
      *) echo "Use true or false for CSIP_PDF_OCR_ENABLED" >&2; exit 1 ;; \
    esac

COPY . .

RUN useradd --create-home --shell /bin/bash appuser && \
    mkdir -p /home/appuser/.cache/huggingface && \
    chown -R appuser:appuser /app /home/appuser/.cache

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=5 \
  CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
