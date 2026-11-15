# Q12: resumable uploads

Public HTTP tests cover out-of-order multipart delivery, byte-identical retries, partial/oversized/conflicting parts, whole-object checksums, completion races, unsupported/tampered part handles, expiration, tenant boundaries and abort. A separate profile sends actual signed part PUTs to the local S3-compatible service.

```sh
TULSHE_API_URL=http://127.0.0.1:8000 TULSHE_S3_API_URL=http://127.0.0.1:8001 \
TULSHE_VERIFY_DATABASE_URL=postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe \
.venv/bin/python -m pytest tests/verification/q12 -q
```

The initial SeaweedFS integration exposed repeated part numbers after a repeated UploadPart, and accepted an old signed part PUT after abort. These are recorded failures until the server reconciliation and bounded cleanup behavior are resolved and independently rerun.
