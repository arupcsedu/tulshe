# Q23: reviewed vendor protocols without live calls

Independent tests exercise fixed Runway and Vertex Lyria protocols through `httpx.MockTransport` only. The hard non-mock gate must reject a fully configured policy before reading a credential or recording an intent. Scope/model/funding/consent failures, lost acknowledgement/restart, immutable terminal outcomes, late cancellation, exact invoice charge/credit allocation, over-cap circuits and bounded real PCM parsing are covered.

These tests authorize no vendor network call and provide no store/provider sandbox qualification. Run `.venv/bin/python -m pytest -q tests/verification/q23`.
