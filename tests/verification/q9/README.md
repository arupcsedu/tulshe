# Q9: direct creation and automatic routing

Baseline: `aae212a`. Owns verification only; production fixes go to the coordinator or implementation owner.

The user replaced quote review/confirmation with one direct creation action. The current composer offers one mode dropdown with Texts, Music, Images, Videos and Research, automatic model selection by default, an explicit model override, and Simple/Standard/Advanced difficulty. An authoritative inline price precedes the enabled action. Internal quote/admission contracts, credit caps, eligibility and explicit external consent still apply.

## Reproduce

```sh
TULSHE_API_URL=http://127.0.0.1:8000 \
TULSHE_VERIFY_DATABASE_URL=postgresql://tulshe:tulshe_dev_only@127.0.0.1:55432/tulshe \
.venv/bin/python tests/verification/q9/run.py
```

Run `TULSHE_BROWSER=chromium|firefox|webkit node tests/verification/q9/browser.mjs` with the local Node toolchain and web server on127.0.0.1:5173. Each engine writes a separate artifact directory; original root-level Chromium evidence stays intact. WebKit can use the private launcher/environment documented in `docs/dev/playwright-webkit-private.md` through `TULSHE_PLAYWRIGHT_EXECUTABLE_PATH`. Launch failure is recorded explicitly. Native mobile Safari remains a separate lane. No old Review-flow browser tests establish acceptance for this change.

## Acceptance queue

| ID | Independent evidence |
|---|---|
| DIRECT-01 | Exactly one mode dropdown and the five current labels; no Review action or quote confirmation dialog |
| DIRECT-02 | Automatic model is the initial selection; difficulty influences route within real available first-party capabilities |
| DIRECT-03 | Mode/task/plan/availability filter precedes automatic route selection; no external provider silently selected |
| DIRECT-04 | An explicit model remains exact or fails; unsupported route options, mismatched group and contradictory selection reject |
| DIRECT-05 | Server catalog identifies the model and maximum before Create; an internal quote matches those terms or pauses admission with updated inline details |
| DIRECT-06 | Inputs lock while an internal quote is pending; editing prepared changed terms invalidates the old quote before admission |
| DIRECT-07 | One click admits one logical job; rapid repeats and lost acknowledgement reuse the same quote/key |
| DIRECT-08 | Stale quote,402 and401 recover without an extra job or losing a scoped draft; private content masks after401 |
| DIRECT-09 | Keyboard navigation and390px reflow reach the same action and inline cost |
| DIRECT-10 | Fixture routes remain clearly labeled; no new live AI or production qualification inferred |
