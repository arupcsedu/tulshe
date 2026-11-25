# 0019 — Apply workspace retention to new uploads

New original assets must honor the workspace policy already used to shorten
existing content. The shared upload reservation now sets its hosted deadline
using the smaller of plan retention and a present workspace override. An absent
or null override keeps the plan limit. A longer workspace setting cannot extend
the plan, and relaxing a policy does not extend an existing reservation.

Ordinary and multipart upload reservations use this same function. Their public
routes already take the workspace lock before rereading its current policy.
Workspace settings take that lock too, so a reservation either sees the updated
policy or is subsequently shortened by the policy update. Completion, including
replay, preserves the stored expiry. No additional lock, policy, migration,
contract field, dependency or pricing change is introduced. Project copying and
accepted worker quote/source deadlines retain their existing behavior.

Verification uses fresh owned PostgreSQL and private encrypted asset storage.
It covers both transports, public step-up and settings, genuine TXT decoding,
completion replay, policy relaxation, both reservation/policy lock orders and
expired download links. The browser sets the policy through Account and uploads
through Project details without starting a job. Exact source bindings, actual
results and cleanup belong in the separate feature evidence; this decision and
its verification plan do not themselves establish runtime acceptance.
