# 0017 — Reuse saved project text files in research

Research Create offers a compact `Choose project text files` disclosure for Auto
and explicit workspace-document models. Users can add ready UTF-8 TXT files
already saved in the selected project without uploading them again. The normal
single Create action, automatic model selection and explicit difficulty remain.

The picker owns a separate paginated file list. Pages containing only exported
reports retain their continuation cursor, so older original files remain
reachable. Selection refreshes each asset through the existing authorized API,
then applies current workspace/project, expiry, readiness, duplicate and bounded
file-count/size checks. It reuses normal attachment IDs, draft recovery, quote
invalidation and server-side source binding; no new backend authority is added.

Pending reads are aborted or ignored after context changes. A failed sign-out
can advance the request epoch without changing the component key; clearing the
picker refreshes that epoch after invalidating old operations. Uploads and
uncertain submissions lock picker changes. Non-local models do not expose it.

Browser acceptance reuses the original four-upload/eight-job document journey:
one source is uploaded from Project details, saved source IDs are selected and
recovered after reload, and pagination traverses actual report-only pages before
older TXT files. Only the real list request's page limit is reduced for that
test; backend cursors and response bodies remain genuine. Selection creates no
upload or job request. Existing report, export, revocation and accounting checks
remain in force.
