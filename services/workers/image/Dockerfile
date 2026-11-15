FROM vllm/vllm-openai@sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833
# The immutable base provides torch2.10.0+cu130, transformers5.5.0 and accelerate1.13.0.
RUN /usr/bin/python3 -m pip install --no-deps diffusers==0.37.0 && /usr/bin/python3 -c "from diffusers import Flux2KleinPipeline, ZImagePipeline"
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
ENTRYPOINT ["/usr/bin/python3"]
