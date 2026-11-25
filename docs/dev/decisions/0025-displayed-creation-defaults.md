# ADR 0025 — Bind displayed defaults to new composer quotes

Native browser testing reproduced a visible 512-token control whose unchanged
value was absent from the submitted quote parameters. The backend correctly
applied its API omission default of 2,000 tokens. The bounded verifier blocked
that dispatch before transport; the failed job released its full hold.

The web composer now resolves the currently selected capability's displayed
parameter defaults and first enum choices before validating and requesting a
new quote. Explicit values, including zero, false and empty strings, remain
authoritative. Separate JSON and calculator opt-ins remain omitted until chosen.
The resolver leaves the editable draft intact and follows model/automatic-route
changes. Saved accepted quotes and their recovery keys retain their original
identity. Batch requests have no equivalent parameter controls and keep their
existing behavior. Backend/API omission defaults are unchanged.

Seven regressions cover defaults, model selection, explicit/falsy values,
opt-ins, validation and saved identity. All 618 web tests, TypeScript checking
and the production build pass on the recorded candidate source. Actual native
browser verification continues on the integrated fix; these local checks do
not themselves qualify model behavior or production readiness.
