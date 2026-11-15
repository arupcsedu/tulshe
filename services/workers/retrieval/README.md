# Isolated retrieval and ASR runtime

The exact public model pins, staging commands, application hooks, evidence and limitations are documented in [docs/research/implementation.md](../../../docs/research/implementation.md).

`stage.py` downloads bounded exact public revisions and verifies each file. `launch.py` runs only the owned CPU cell, with no host ML package changes or GPUs. `runtime.py` implements the native model-card pooling/scoring and a separate Whisper transcription adapter. `server.py` exposes authenticated request-scoped endpoints. `client.py` validates identities, finite normalized vectors/scores, actual token usage and byte limits; no failed call is retried automatically. All request caches and model input buffers are invocation-local.
