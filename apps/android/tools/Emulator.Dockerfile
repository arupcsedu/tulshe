FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libnss3 libx11-6 libxcb1 libpulse0 libxkbcommon0 libdbus-1-3 libasound2 libvulkan1 && rm -rf /var/lib/apt/lists/*

ARG TULSHE_UID=1006
ARG TULSHE_GID=1006
RUN groupadd -g ${TULSHE_GID} tulshe && useradd -u ${TULSHE_UID} -g ${TULSHE_GID} --create-home --home-dir /tmp/tulshe tulshe
