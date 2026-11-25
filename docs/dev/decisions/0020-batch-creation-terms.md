# 0020 — Show each batch item's accepted terms

Batch creation already compares a fresh quote with displayed capability terms.
It must show the actual retained terms when those values change. Pending items
now display their model, maximum credits, hosted retention, declared generation
time, funding, price expiry and cancellation/data terms from their own quote.
Unquoted items use the current capability. A missing declared generation time
does not become an invented deadline. The cumulative maximum excludes admitted
items and adds each remaining item's individual cap.

The batch reuses single Create's availability checks. An expired or unusable
ready quote is refreshed for that item. A valid quote already shown to the user
keeps its key and does not repeatedly reconfirm against an older catalog.
Unusable fresh availability is rejected before storing or submitting it.
Submitting and uncertain attempts preserve the original quote and key across
reload and retry, even if their old terms or capability are no longer current.
The shared unavailable-terms notice makes no promise to replace that identity.

Generation-limit rendering is extracted unchanged from JobProgress, with its
existing named export retained for compatibility. App and the shared quote
validation helpers retain their behavior. No backend, contract, dependency,
pricing or model policy change is introduced, and no Review action is added.

The actual verification plan retains the existing six-job structured-JSON
journey, then tests a two-item ordinary batch. Another authenticated browser
saves shorter workspace retention after the original catalog loads. The first
batch action must display the new quote without admission. Losing the real
admission response must recover the same quote, key and job after reload; the
second item must receive its own identity and settle once. Exact source-bound
results and cleanup are recorded separately in feature evidence. Synthetic
development output does not qualify native model behavior or quality.
