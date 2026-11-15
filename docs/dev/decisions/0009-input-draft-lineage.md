# Retained original inputs and fresh job lineage

Status: implemented for text and research in the local backend/web scope.

Project copies preserve assets and timelines. They do not recover the original
prompt or question of a prior job. `GET /v1/jobs/{id}/draft` provides that separate
operation to a current owner, admin or editor of the source workspace. Its
response is private and must not be cached.

The response contains the retained original input and parameters, source project
and job IDs, and original canonical capability/model/release. The composer
restores the capability explicitly, including when the source used Auto. A safe
but currently unavailable model remains an explicit unavailable selection.
The operation creates no quote, job or hold and returns no submission key,
authorization consent, or old quote for reuse.

Creating another version requires the ordinary fresh quote and admission path.
Its optional top-level `parent_job_id` is frozen in the quote payload and exposed
on the resulting job. Text and research may branch between their supported
modes, within the same project and workspace. Other modes require detaching
the lineage. Current eligibility, parameters, terms, price, safety and funding
rules apply to the new request; an old job grants no authority to infer again.

The draft endpoint, new quote and admission reject a removed, expired,
withdrawn or foreign parent. Reversible project archives must be restored first.
Original input asset references must still be ready, authorized and retained.
Admission rechecks these conditions even when the parent changed after quote.
An already admitted idempotent retry still recovers its existing job.

The parent ID is metadata in existing immutable JSON payloads; no SQL migration
is required. It is optional in the shared contracts and older consumers may
ignore it. Owner PostgreSQL/API tests cover restoration without reservation,
fresh child admission, replay, revocation, project scope and role boundaries.
This adds local source functionality, not model, device or launch qualification.
