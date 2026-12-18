# Private LTX production verification

Sanitized evidence for the [execution report](../../../docs/verification/ltx-private-production-20261218.md).
These records cover engineering prerequisites. No dataset or T0–T9 matrix is
complete, and no model improvement or release is qualified.

Verify the public JSON bytes with `sha256sum -c SHA256SUMS` in this directory.

| Record | Scope |
| --- | --- |
| `serving-protocol.json` | Historical first-attempt preregistration; superseded by a separately frozen v2 |
| `first-attempt.json` | Preserved member-budget failure before GPU 4 admission |
| `funding-controls.json` | Full-budget admission guard and focused tests |
| `cpu-controls.json` | Initial CPU/build tests, retained failures and corrected fixture verification |
| `pre-native-preservation.json` | Corrected preflight observer checks; earlier observations retained privately |
| `native-serving.json` | Actual v2 web admission, GPU 0 agent calls, GPU 4 MP4s, both-stage adapter application |
| `post-serving-preservation.json` | Canonical/credit/138-container checks before the later stopped training-package refresh |
| `validation-scope-fence.json` | Trusted-manifest input guard, 44 CPU cases, one live validation-input check and CPU package refresh |
| `final-web-checks.json` | 1,258 unit tests and actual post-refresh browser reads of the existing pair |
| `final-deployment.json` | Final independent canonical/runtime/container audit after package refresh |

Private source reports, raw MP4s, authenticated browser captures, approved-pair
records, signatures, adapter bytes and database snapshots remain in protected
operator storage. Public hashes bind these summaries to retained evidence;
the public summaries alone cannot reproduce private signatures or inspect
unpublished video quality. Rebuild inputs and qualification limits are described
in the [operator guide](../../../docs/dev/ltx-private-production-evaluation.md).

`cpu-controls.json` and `funding-controls.json` record their earlier 1,237-test
web runs; the later final run contains 1,258 tests in `final-web-checks.json`.
The first batch's unrelated-container discrepancy remains disclosed in its
[historical report](../../../docs/verification/ltx-kubric-curriculum-20261218.md).
