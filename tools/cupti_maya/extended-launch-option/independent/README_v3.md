# Additive extended-launch verifier v3

This source-only option keeps the original extended verifier and its 49 CPU controls unchanged. `extended_verification_v3.py` uses `extended_numeric_v3.py`, the frozen baseline lifecycle/custody checks, and two separately rooted original GPU0 control proofs verified by `calibration_verification_v2.py`.

The ordinary Runtime430/Driver652 pair requires closed, strictly nested callbacks with the same correlation, context, stream and configuration, zero attributes, successful API returns, matching activity geometry, and a successful outer Runtime API activity. A nested Driver API activity may be absent only inside that exact Runtime callback frame; standalone Driver API activity remains mandatory. Orphan, duplicate, unknown, failed and unjoined observations are refused.

Captured Driver652 adds an exact creator-frame/launch-entry/source-node join and follows historical clones to match replay geometry against the captured configuration. Kernel source type comes from the separate native controlled node query. Captured Runtime430 remains refused: separate ordinary-pair and captured-Driver controls do not establish that composition. Attribute-bearing, cooperative, cluster, device and unknown launch modes remain refused.

`verify_record(record, expected, outcome, receipt_sha, input_expected, calibration, calibration_expected, calibration_sha, capture_calibration, capture_calibration_expected, capture_calibration_sha)` accepts the two proof/pin pairs separately. Both pin documents have the exact keys `schema_version`, `proof_sha256`, `receipt_sha256`, `root_run_sha256`, `control_source_sha256`, `control_binary_sha256`, `control_build_id` and `verifier_sha256`. Their schemas are `tulshe-maya-extended-native-calibration-pins-v1` and `tulshe-maya-captured-extended-native-calibration-pins-v1` respectively. The paired proof schema is `tulshe-maya-extended-native-calibration-verification-v2`; the captured proof schema is `tulshe-maya-captured-extended-native-observation-verification-v1`.

The model receipt schema is `tulshe-cupti-indexed-maya-source-gpu0-extended-v2`, with creator policy `captured_driver_307_652_kernel_281_memcpy`. The output schema is `independent-indexed-maya-source-gpu0-extended-verification-v3`. This verifier does not confer model-result acceptance, complete physical GPU accounting, actual operating cost or production qualification.

The executable source closure has eight modules: the three additive modules named above; frozen `extended_verification.py` and `extended_numeric.py` (the calibration verifier bootstrap); `tools/cupti_maya/independent/maya_verification.py`; `tools/cupti_maya/independent/maya_numeric.py`; and `tools/cupti_control/receipt.py`. Pin all eight before running. The original `calibration_verification.py` is retained for reproducibility of the original paired refusal; it is not executed by this new closure.

Run CPU controls from the project root:

```sh
python3 -m unittest discover -s tools/cupti_maya/extended-launch-option/independent -p 'test_*.py' -v
```

CPU fixtures are synthetic. They grant no native execution authority and do not replace an independently accepted original model capture.
