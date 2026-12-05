FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libpq5 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --chown=10001:10001 . /app
RUN pip install --no-cache-dir -r requirements.lock && useradd --uid 10001 --create-home tulshe && mkdir -p /data && chown tulshe:tulshe /data
USER 10001
ENV TULSHE_DATA_ROOT=/data PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["uvicorn","services.api.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]
