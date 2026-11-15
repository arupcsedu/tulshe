# Direct-create verification

Current authoritative reports are `run.json`, `browser.json` and `legacy-run.json`. They record the tested source commit and whether source changes were pending. Filtered browser reports and failure screenshots preserve earlier investigations; they do not override the final full report.

The suite exercises the live local API backed by PostgreSQL and the Chromium app. Quote-price drift,401,402,409 and a lost admission acknowledgement are controlled browser fixtures. Those fixtures establish client recovery behavior, not live provider or model quality.

| Finding | Independent regression | Resolution |
|---|---|---|
| A401 during Create masked the draft but left the old busy state active, disabling sign-in buttons | `expired-session-masks-and-restores-scoped-draft` | Creation cleanup now releases its old busy state after a scope change; reauthentication and draft restoration pass |
| A different `model_id` behind the same explicit capability could be admitted on a second Create while the dropdown still named the old model | `explicit-model-identity-drift-cannot-admit-under-old-selection` | Explicit selection now checks model identity before storing or submitting the quote; no admission occurs in either attempt |
| Native uncertain retry depended on current displayed terms, so a missing catalog or removed model could prevent recovery of the original quote/key | Native controller source review, plus owner's Android pending-retry regression | Both native controllers retry a pending request before fresh-preview validation. Native build/rule evidence is separate from device qualification |
| A shared API restart briefly interrupted one legacy test and one focused browser run | Stable-server reruns | No functional regression reproduced; final runs use the stable API process |

Covered behavior includes the exact Texts/Music/Videos/Research dropdown; Auto default and all three difficulty choices; first-party eligibility filtering; Free-plan fallback/denial; exact model overrides; external consent; inline maximum cost; prepared-quote invalidation; rapid taps; original quote/key recovery after a lost acknowledgement; stale-price/credit/auth errors; keyboard operation;390px reflow; and an automated WCAG AA scan.

Text and music currently share their sole eligible fixture model across difficulty levels, with the limitation recorded in routing metadata. Research and video use distinct eligible presets. This revision does not establish new live AI, native-device, provider, storefront or production qualification.
