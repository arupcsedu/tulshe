FROM python:3.12.12-slim-bookworm@sha256:593bd06efe90efa80dc4eee3948be7c0fde4134606dd40d8dd8dbcade98e669c
COPY pillow-12.0.0-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl /wheels/
RUN pip install --no-index --no-cache-dir --no-deps /wheels/*.whl && rm -rf /wheels
COPY ffmpeg ffprobe /usr/local/bin/
COPY DejaVuSans.ttf fonts.conf /opt/fonts/
COPY worker.py /opt/sandbox/worker.py
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp FONTCONFIG_FILE=/opt/fonts/fonts.conf FONTCONFIG_PATH=/opt/fonts NVIDIA_VISIBLE_DEVICES=void CUDA_VISIBLE_DEVICES=""
WORKDIR /work
USER 65532:65532
ENTRYPOINT ["python","/opt/sandbox/worker.py"]
