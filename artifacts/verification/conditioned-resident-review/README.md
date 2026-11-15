# Independent resident hardening review

This packet contains CPU-only tests of `infra/gpu/resident_hardening.py` and
`services/workers/isolated_entrypoint.py`. It performs no Docker operations,
resident mutation, CUDA initialization or model inference.

The failure-injection regression initially reproduced a stopped original cell
after a successful stop followed by a failed rename. Recovery did not cover the
first mutation. The controller owner moved that mutation inside rollback and
attests the original container identity before restoring its name and state.
`rollback-before.txt` preserves the failing assertion; `rollback-after.txt`
preserves the corrected test result. The fixture reflects Docker's mandatory
`Name` and snapshots `State.Running` at each inspect call.

The other checks verify constructor and generation use the same physical lock,
CUDA drain occurs before HTTP serving and after generation, constructor hooks
avoid a nested-lock deadlock, core adapter file hashes remain unchanged, bounded
thread settings precede invocation, and the launch plan retains upstream
`/opt/source` paths while removing the broad app mount and inline service token.

```sh
.venv/bin/python -m pytest -q tests/verification/conditioned_resident_review
```

Result: 3 passed, exit 0 (`independent-after.txt`). These are mocked controller
and CPU lock checks. They do not qualify an actual replacement startup or any
inference performance. The controller's conditioned-image result requires the
operator to update only `/targets/kandinsky6-image/runtime_image_digest` before
resuming public traffic, preserving the separate audio and Wan target entries.
