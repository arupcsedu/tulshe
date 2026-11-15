FROM python:3.12.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libpq5 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . /app
RUN pip install --no-cache-dir -r requirements.lock && useradd --uid 10001 --create-home tulshe && mkdir -p /data && chown tulshe:tulshe /data
USER 10001
ENV TULSHE_DATA_ROOT=/data PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["uvicorn","services.api.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]
