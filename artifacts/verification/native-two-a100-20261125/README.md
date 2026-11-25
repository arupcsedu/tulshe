Actual native component checks pass at product source
`253ea3927a28b951bf38c46598a80843e410ff99`: eight single-attempt text/JSON
requests on physical A1000 and two original stock-voice speech generations on
physical A1004. [current.json](current.json) contains sanitized results, pinned
runtime/source identities and SHA256 bindings to 25 completed private receipts,
snapshots and the independent offline reconciliation. The [full report](../../../docs/dev/native-two-a100-20261125.md)
explains the checks and remaining scope.

Four JSON outputs pass both current and independent schema validation; two
one-token streams truncate correctly. The missing-name control returns HTTP400.
Cancellation closes the client after HTTP headers, with no response bytes or
final usage recorded; this does not prove remote abort. The six complete SSE
streams match native full-message prompt-token counts exactly. The Unicode
cases establish transport/schema behavior, not language quality.

Ryan and Aiden produce 142,080/90,240 fully read mono PCM frames at 24kHz,
lasting 5,920/3,760ms. Both WAV hashes/sizes match native provenance and full
independent decoding. Request purges complete and plaintext scratch is removed.
No human listening assessment is claimed.

Both phases clean up and restore the exact original unrelated service, with its
original configuration and HTTP200 readiness. The final independent live check
at 14:14:58UTC confirms all twelve owned cells stopped and attested, both test
controls released and no faults. The foreign service's original four-card
placement is separate from Tulshe's execution on only0/4. Business totals,
68 protected records, 47 historical hashes, all72 Docker identities, signed DENY
binding, installed distributions and the original stash are preserved.

The cold-start fingerprint correction passes64 controller tests, including19
new cases. All fifteen application services were refreshed with that correction
and are healthy. The earlier authenticated web smoke belongs to its recorded
clip-framing source; this metadata does not claim a new native browser campaign.

Earlier preflight, nullable-Docker-metadata and proxy-startup failures remain
false. Exact manual recovery after the first start is a separate receipt. The
GPU4-containing window remains false overall despite its accepted speech
component; the later GPU0-only retry passes independently. A supplemental
wrong-health-path diagnostic is also retained separately from its corrected
read-only check. None is relabeled by the passing component summary.

Public profile flags remain unchanged. Other native profiles, registered schemas,
calculator tools, application end-to-end publication, FP8/64K, human quality,
capacity/latency and production readiness need their own evidence. GitHub CI
repair and hosted waits remain skipped.
