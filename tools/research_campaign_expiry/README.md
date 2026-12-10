# Owned research QA expiry

The helper defaults to a full preflight dry run. A real run requires an immutable helper/control directory outside the campaign, an honest closed-resource handoff and an exact frozen inventory. The focused December4 completion report records the actual campaign schedule; these templates alone perform no scheduling. Tests mutate synthetic temporary directories only.

**December 10 update:** the retired campaign described below has now been
removed through a separately frozen, reviewed early-cleanup manifest, using the
maximum permitted 86,400-second buffer. Freeze, immediate dry-run and actual
deletion passed without a force or clock override. The helper removed 8,697 files
and 3,422 inventoried directories including the campaign root; the temporary
quarantine was also removed. The root is independently absent, all 17 main
services remain running, and main runtime/inventory, sanitized summary and ledger
remain preserved. All three exited owned CPU cleanup containers were closed.
The earlier failed preflight and old helper remain unchanged. No timer was
installed. See [the actual public proof](../../artifacts/verification/local-completion-20261210/research-retention.json).
The schedule below remains historical context, not an outstanding deadline.

The execution context retained UID 1006 and only the process-read capabilities
`SYS_PTRACE` and `DAC_READ_SEARCH` after dropping setup privileges. It used a new
CPU-only, network-disabled, read-only-rootfs context with host process visibility;
its AppArmor exception did not alter existing services. These controls apply to
this explicitly reviewed cleanup, rather than a general application deployment.
The published initial `/proc` owner-stat race fix has 37 synthetic passing cases;
an already-exited PID is skipped while protected or live references still block.

The exact reference-capture.json currently declares earliest_expires_at **2026-12-11T13:44:52.812719+00:00**. Its first page/reference source agrees; other pages are later and profile approval expires 2027-01-02. The helper derives the minimum of the receipt's explicit page/source/capture expiries, per-source retrieved_at+retention_days (at most7), outer earliest expiry and profile approval expiry. Nothing is inferred from article dates.

With the default 3600s buffer, due_at floors to **2026-12-11T12:44:52+00:00**, safely before expiry. The timer template uses that exact UTC value; root must compare it with the FINAL frozen manifest before installation.

## Required handoff before root freezes anything

1. Integrate/preserve the reviewed code/patches and sanitized report outside A. Include at least one immutable outside-A preserved-artifact file whose actual SHA will remain available; the helper checks those bytes. Sanitization/integration is root's separate reviewed assertion, not inferred from a checksum.
2. Finish all agents and close/reap only the campaign's known owned staged processes/containers/cgroups/resources. Ensure physical model weights, active main runtime configs, receipts and services live elsewhere and do not use A. Root supplies the known owned PID/UID/start-tick pins in an honest private handoff; helper refuses the still-original process and never kills anything.
3. Install a VERSIONED immutable copy of expire_campaign.py OUTSIDE A, in private persistent control storage. Also put manifest, handoff, mutation journal, receipts and final public scalar proof outside A. Deleting the only helper/manifest inside its own scope is prohibited.
4. Supply current runtime-config paths outside A. Choose stable private deployment configuration files. Their frozen bytes/identity must remain unchanged and contain no campaign path references. Even an unrelated guard update requires a new reviewed manifest/handoff; do not select rapidly changing active-cell receipts as guards. The helper also inspects only this account's current process metadata/cwd/fds/environment/mount records for campaign references, with no contents or identifiers emitted.
5. Remove/resolve any closed owned non-file resource or unreadable/foreign-UID file BEFORE freezing. Sockets, nested mounts, foreign-owned entries, cross-device descendants, hard links, oversized/deep trees and non-private control files block. Do not broaden permissions or touch unrelated resources to make the scan pass.

The handoff template is deliberately incomplete/false. No actual closure or artifact preservation is fabricated. Root alone completes it after its cleanup, model restoration and source publication.

## Freeze and review: root only

Create a private0700 control directory and receipt directory outside A. Never point these at another private campaign scheduled for the same deletion.

Compute the exact SHA of the installed helper and use:

    /ABSOLUTE/PYTHON -I /PRIVATE/CONTROL/expire-SOURCE_SHA.py freeze \
      --root /raid/arup/tulshe/.data/research-grounding-20261204 \
      --manifest /PRIVATE/CONTROL/new-manifest.json \
      --helper-sha256 ACTUAL_HELPER_SHA \
      --handoff /PRIVATE/CONTROL/closed-resources.json \
      --runtime-guard /PRIVATE/ACTUAL/MAIN/runtime-config.json \
      --preserved /ABSOLUTE/IMMUTABLE/sanitized-summary.json \
      --buffer-seconds 3600

Output is scalar status/hash/counts, not file bodies, keys, raw paths, process IDs, titles or source text. The private manifest freezes each owned relative path, type, UID/device/inode/mode/size/time/SHA. Symlinks freeze readlink bytes and are never traversed. Controls are exclusive-create0600 under0700.

Default sweep is a complete preflight dry run; it writes nothing in A and creates no journal. Invoke with the frozen manifest SHA/helper SHA and --control outside A. --execute before due returns not_due. Run dry preflight immediately before installing the timer. No force/recursive cleanup fallback exists.

Do not leave runtime/agents writing in A after the explicit exclusive-writer handoff. An inventory is not a mechanism to stop writers. The current account's process-reference scan, pinned resources and fresh guard observations add checks but cannot turn an untrue handoff into proof of quiescence.

## Deletion behavior and failure custody

- Full preflight compares the frozen tree before mutation. New/changed files block all initial deletion.
- Anchored nofollow directory descriptors keep traversal within known directory identities. Linux renameat2(RENAME_NOREPLACE), accessed through stdlib ctypes, atomically moves each verified regular file/owned symlink into a private owned quarantine INSIDE A. There is no replacing rename fallback.
- Every move has a durable intent in the OUTSIDE-A journal. Post-rename inode/stat/hash checks prevent deleting a changed captured object. A changed capture is restored only with an atomic no-overwrite rename; otherwise it remains quarantined and named in the journal.
- All staged contents/remaining directory identities are compared again before any unlink. Unknown entries are preserved. Before each unlink, the quarantined object's identity/bytes and anchored location are checked again. Only frozen objects are unlinked; only verified empty directories are removed. There is no rmtree, glob deletion, Docker command, process stop or external-target deletion.
- A later failure after prior unlinks returns partially_deleted with the exact acknowledged deletion count. Pending unacknowledged operations remain in the journal. A new run is fenced as prior-attempt reconciliation, never an automatic new cleanup or a false no-mutation success. Root reconciles the original journal before any replacement inventory/action; preserve that journal.
- Receipts and the journal remain outside A. A receipt-write failure after successful unlink reports deleted_receipt_unavailable rather than blocked/no deletion. Already-absent roots are reported as an absence observation, not a new deletion.
- This is owned filesystem unlink/removal evidence. It does not prove physical SSD overwrite, external backup deletion, removal of a malicious same-UID copy, or uninterrupted host availability.

## Root-only systemd user installation

The supplied .service.in/.timer.in files are templates, NOT installed units. Fill absolute interpreter/helper/control/manifest/receipt paths and both SHA pins only after the final freeze. Keep the immutable helper/control directory outside A and retain receipts. Use the exact frozen due_at, never a guessed date. The current template calendar is 2026-12-11 12:44:52 UTC with 1s accuracy, zero randomized delay and Persistent=true.

Root should validate the rendered calendar/unit syntax and run the rendered service's preflight without --execute before enabling its timer. Root alone installs/daemon-reloads/enables/schedules. Existing user bus availability does not itself prove a unit is installed, enabled, or will run. A host unavailable through the deadline cannot meet a wall-clock deletion guarantee; Persistent=true catches up but cannot rewrite that missed deadline. Monitor the scalar outcome and any blocked/partial state during the one-hour buffer; no automatic forced cleanup or notifications are invented.

The service intentionally avoids unverified user-namespace sandbox options that could prevent its only retention run. The helper is stdlib-only with no sockets, subprocesses, vendor/model/DB/GPU methods. The frozen-source check and explicit allowed inventory are its mutation boundary.

## Tests performed

    PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
      tools/research_campaign_expiry/test_expire_campaign.py \
      -p no:cacheprovider

33 synthetic tempdir cases passed before packaging: exact policy/min deadline; dry/notdue; full owned deletion; external symlink target preservation; unknown/changed files; symlink root; hard links/mounts; source/manifest/preserved/guard failures; known process/PID reuse/live reference; post-check source/link swaps; atomic destination collision; unknown staged additions; partial deletion and retry fence; self/control placement; receipt failure after deletion. These are source-contract tests, not actual expiry or resource-closure proof.
