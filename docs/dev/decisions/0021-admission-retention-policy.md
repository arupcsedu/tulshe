# 0021 — Enforce current retention before a new admission

A saved quote must not start new work with retention longer than the current
plan, workspace and capability permit. The pre-fix isolated reproduction obtained
a 30-day quote, saved one-day workspace retention through the public API, then
admitted that old quote and held 20 test credits. The queued job was canceled and
the original hold fully released. This is preserved as a failed requirement
baseline, separate from successful reproduction and cleanup.

New admission now compares the saved retention with the current effective cap
while holding the existing workspace lock. A longer saved value receives the
existing `stale_quote` error before creating a job, hold, outbox or capacity
reservation. The caller obtains fresh terms. A stricter quote remains usable
after policy relaxation; neither its payload nor an existing job is rewritten.

Authorized same-key recovery stays before fresh-quote validation. An already
admitted job remains the same job after policy changes or quote expiry. Conflicting
keys retain their existing error. This change does not resolve or alter the
separate policy for publication of work that was already admitted.

Verification covers the original failure, rejection without financial work,
fresh quoting, stricter retained terms, expired-quote recovery, key conflicts and
both real workspace-lock orders. The browser holds an actual quote response while
another Account context saves the shorter policy, then checks rejection, saved
draft recovery and fresh-term creation. Exact results, synthetic CPU/model scope,
source binding and owned-resource cleanup are recorded in the feature evidence.
