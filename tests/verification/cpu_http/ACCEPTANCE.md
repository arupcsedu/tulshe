# Independent CPU HTTP acceptance

These checks use actual loopback request handlers from both serving modules and
a recording business boundary. They initialize no tokenizer, model, CUDA,
database, private registry, release or existing service. Small instance-owned
policies are trusted test overrides; production defaults must remain unchanged.

Both modules are exercised through their real `build_server` API and the shared
`HTTPPolicy`. The 71 HTTP and 11 proxy cases use independently defined acceptance
conditions:

| Case | Required observation |
| --- | --- |
| Incomplete headers, no bytes | Connection closes within the test header idle budget; slot recovers; no generation |
| Trickle headers | Continued writes inside idle budget cannot extend the absolute header budget |
| Incomplete authenticated JSON body | Body idle close releases only its handler and connection |
| Trickle body | Continued body bytes cannot extend the absolute body budget |
| Admission overflow | At capacity, another connection is rejected promptly; health and ordinary requests recover after release |
| Instance isolation | Saturating one owned instance does not consume another instance's admission slots |
| Bad/missing auth | 401 before reading a declared unfinished body; no business call |
| Unknown authenticated route | 404 without waiting for an unfinished body; no business call |
| Body size/framing | Reject missing, zero, negative, noninteger or excessive Content-Length, duplicate length, transfer encoding and conflicting framing before generation |
| Malformed JSON | Bounded generic rejection with zero business calls |
| Complete ordinary request | Exactly one business call and one complete valid JSON result, preserving Unicode and literal text |
| Business exception | Generic rejection excludes internal exception text; connection and slot recover |
| Active generation | An input timeout cannot close/release a slot after a complete body entered generation |
| Active disconnected caller | Closing the client while generation is blocked cannot free its slot or dispatch another call; another complete operation receives 429 before business dispatch |
| No unexpected redispatch | Completing/closing one request never causes an implicit second generate call |
| Shutdown | Release recording blockers, stop only owned listener/threads, prove port closed/rebindable and no owned handler left |

Absolute-budget tests keep a writer running until server closure, so a later idle
timeout after the writer stops cannot masquerade as an absolute deadline. They
use generous outer test deadlines rather than claiming a production latency SLO.

Legacy signed source compatibility is a separate prerequisite for any release:
strict old public-core3/private6 snapshots remain readable/launchable with no
new bounds claim. A fresh legacy-public launch additionally verifies the single
reviewed package-init digest. Current public-core5/private7 snapshots bind the
package init and shared module. Helper presence selects exactly one closed
legacy/current filename set; its signed expected digest must match, with no
fallback after mismatch. Existing running cells, release IDs, snapshots and main
policies stay untouched. Registry/source-closure tests are owned separately.

Proxy acceptance uses only an owned upstream at `127.0.0.2` and its loopback
forwarder at `127.0.0.1`, sharing one kernel-assigned port. It covers 8/default
and 2/override admission, rejected-socket task retention, recovery without delayed
dispatch, accept-scoped connect/drain deadlines, actual 512-KiB byte preservation,
write-half-close with the reverse response preserved, and complete owned-task
shutdown. Delay instrumentation wraps real upstream socket I/O only; it creates
no external service, model or alternate network destination.
