FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt requirements-ml.txt ./
# INSTALL_ML=0 skips local Whisper + embedding RAG (smaller image; Groq Whisper + keyword RAG still work)
ARG INSTALL_ML=1
RUN pip install -r requirements.txt && if [ "$INSTALL_ML" = "1" ]; then pip install -r requirements-ml.txt; fi
COPY certs/ /usr/local/share/ca-certificates/extra/
RUN update-ca-certificates
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
COPY packs ./packs
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
