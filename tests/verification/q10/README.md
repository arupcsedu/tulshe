# Q10: Images and remaining implementation audit

Baseline: `29e76f2`. This packet owns tests and sanitized evidence only.

The Images acceptance lane requires a fifth creation option, server-owned Auto/difficulty and exact manual model selection, no Review step, validated image parameters, rejection of unsupported references before reservation/dispatch, one capped/idempotent job, and a published image that actually decodes and matches its manifest. Live model output and deterministic image fixtures remain separate evidence profiles.

```sh
TULSHE_API_URL=http://127.0.0.1:8000 \
TULSHE_VERIFY_DATABASE_URL=postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe \
.venv/bin/python -m pytest tests/verification/q10 -q
```

The independent full-brief audit is under `artifacts/verification/requirements/`. It distinguishes code that is missing or partially implemented from external qualification prerequisites. A model, credential or runner dependency blocks only its dependent lane.

With the pinned private FLUX worker explicitly enabled, add `TULSHE_VERIFY_IMAGE_OUTPUT=1` to exercise one actual 256×256 HTTP result. The standalone browser runner uses one 512×512 result and an injected lost acknowledgement of its real admission:

```sh
TULSHE_VERIFY_IMAGE_OUTPUT=1 .tools/node-v22.23.5-linux-x64/bin/node tests/verification/q10/browser.mjs
.venv/bin/python tests/verification/q10/review_gpu_evidence.py
```

The GPU review independently hashes and fully decodes the three original 512/768/1024 PNG files, checks every PNG chunk CRC, and matches the runtime image and model pins. These are bounded inference smoke results, with no quality or production readiness claim.
