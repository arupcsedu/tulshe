# Actual main web private CPU canary — 20 November 2026

`20261120T140713Z-6bdfa0/result.json` passes all 25 canonical checks against the
existing main web on port 5173 and API on port 8000. No fixture endpoint or
substitute server supplied this result. Source file SHA-256 values are recorded
and unchanged during execution; the starting product commit is `37f394b` with
private deployment implementation `00295db`. The final Staff input fix is
identified by its recorded source hash.

The Local operator used a fresh fixture step-up and the Staff UI to qualify the
original public CC0-trained `pretrained-release-dc57e0042fde08c4` for
`workspace_alpha`. The backend derived its sole current owner, `user_alice`;
`user_operator` remains the separate audit actor. Exactly one completed durable
admin action, `admin_0ec6c73e1ede4f8a93a7239ff86efc48`, authorizes
`private-release-ae962c17fa3a1bc0cdab596e`.

Alice then created **Engineering canary - private CPU -
20261120T140713Z-6bdfa0**, explicitly selected the private model, and submitted
the original `hello tulshe` prompt with a six-token output ceiling. One Create
produced `job_7a15493c8a874880a90dc2ec2f06e29c`: four input tokens, six output
tokens, one durable native intent, one outbox and one 20-credit settlement.
Available credits changed from 2,560 to 2,540, with zero held credits and no
funding mutation. The UI displayed the canonical result and had no Review button.
Only the output SHA-256, usage and provenance are retained in this evidence.

Canonical runtime purge completed and the native encrypted response row is
`purged` with a NULL response. The exact signed namespace-owned CPU container
and its internal network remain running and available for Alice. Its separate
deployment grant expires at **2026-11-21 14:06:30 UTC**. Original public training
provenance remains separate; this proves a bounded deployment of the public CC0
fixture, not private-corpus training, generic adapter acceptance or production
quality. Public routing, native services, rights and funding were unchanged.

Two earlier receipts are retained:

* `20261120T140356Z-594953/result.json`: the first 200 workspace suggestions
  excluded Alpha (rank 1,835 of 1,900). It stopped before qualification intent.
  The Staff workspace field now accepts a known existing ID with bounded
  datalist suggestions; current-owner validation remains server-side.
* `20261120T140618Z-e455f6/result.json`: qualification completed once, then the
  collector read Alice's session before asynchronous login completed. No project
  or job was submitted. The passing run waited for login and reused that exact
  completed qualification; there was no duplicate probe or extra charged job.

The opt-in source is
`tests/verification/private_adapter/main_canary.{py,spec.ts}`. Run the Python
collector with `--run` only when another explicit main canary is authorized;
each new successful run creates a new project and can spend 20 existing credits.
It never grants credits or automatically retries an uncertain action/job. The
`--collect-only .data/private-main-canary/<run>` option performs only canonical
read-only follow-up checks, without submitting another action or job. Browser
traces, screenshots, video and page snapshots are disabled; no raw model output
or service/session token is written to this artifact.
