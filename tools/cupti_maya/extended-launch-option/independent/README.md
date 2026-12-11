# Extended-launch independent verification

These standard-library Python modules operate on existing numeric evidence.
They never load CUDA/Torch or call Docker, a database, the app, a GPU, or a
model. The source-only controls have no native origin or qualification.

`extended_numeric.py` retains the pinned baseline's graph/source-creator,
kernel, attribution and lifecycle algorithms. A launch has the original
17 fields plus `launch_config`, `runtime_result` and `driver_entry_sequence`.
The only new supported Driver CBID is 652; its optional nested Runtime CBID
must be 430 with equal correlation, context, stream and configuration. Both
observed returns must be zero. The actual Driver entry must precede its exit
and lie strictly inside a Runtime frame when present. Global sequence IDs
and serial per-thread frames remain checked. Runtime-only launches, other
CBIDs, nonzero attributes and captured Ex creators remain refused.

Every kernel also carries `execution_config`: actual grid, block and dynamic
shared-memory fields. Dimensions and shared memory preserve their signed
CUPTI representation; negative or out-of-range activity fields are refused.
Ex activity geometry must equal the recorded attribute-free launch config.
Only this additional geometry metadata is removed before the unchanged core
join; API IDs, correlations, graph/source identities and intervals are never
relabelled. Source readers retain regular-file, ownership, non-symlink,
non-group-writable, bounded-size and stable-byte checks.

`calibration_verification.py` checks the original tiny native recorder's
separately pinned raw receipt, expected source/build/binary/SDK/image pins and
exclusive GPU 0 root outcome. The paired route requires one Driver-only 652
launch and one strict nested Runtime 430/Driver 652 pair, two matching kernel
activities, exact 11/22 readbacks, successful explicit APIs and a zero-loss
closed buffer/drain lifecycle. The captured route requires an independently
queried kernel node created inside the captured 652 frame and one matching
graph replay/readback. Its distinct observation proof grants no model creator
authority. Internal-launch activity kind 48 is retained by the raw recorder
but remains a separate unsupported enqueue class here; its unused CBID cannot
be repurposed as a public callback identity.

`extended_verification.py` preserves the full baseline receipt verification
body, using the distinct `tulshe-cupti-indexed-maya-source-gpu0-extended-v1`
schema and new numeric joins. Any Ex launch additionally requires the
separate accepted paired-calibration proof and root-pinned proof/raw/root-run/
source/binary/build/verifier hashes. Its hardware, Driver, Runtime, SDK and
image must match the model experiment. A `passed` boolean or a CPU fixture
alone cannot satisfy this prerequisite.

Both verifier CLIs require private mode-0600 inputs and exclusive output
creation; inspect `--help` for their exact arguments. Preserve failed originals.
The accepted numeric outputs still leave full-request GPU time, model
qualification, physical GPU work, costs and cryptographic origin unqualified.
Those require the separate root/native custody and outcome acceptance.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover \
  -s tools/cupti_maya/extended-launch-option/independent -p 'test_*.py'
```
