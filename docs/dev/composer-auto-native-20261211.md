# Auto creation and test credits — December 11, 2026

Auto now follows the selected task and uses a compatible native model on the
configured two-A100 installation. A ready compatible public model takes priority;
otherwise Create loads an approved cold model before continuing the original
request. Texts produces text, Music defaults to song audio, Images produces an
image, and Videos produces video. Explicit model choices retain their exact task.

The previous fixed Auto lists ignored the running native 720p video profile,
offered no cold image path, and substituted synthetic text/song/video fixtures.
Alice's workspace also had only 25 available credits. These conditions explain
the reported unusable responses and media options.

## Implemented behavior

- Native Auto checks task, inputs, output type, availability and explicit-only
  policy. Private, reference-required and provider routes remain explicit.
- Cold preparation supports base FLUX on GPU0 and ACE-Step song, SD video and
  native 720p video on GPU4, in addition to the original text/pair/optional 64K
  paths. Migration042 constrains the exact capability/device pairs.
- A single Auto Create click can load and create. Its in-memory continuation
  binds the original preparation key, workspace, task, draft, project, ordered
  inputs, model pins, effective parameter specifications and displayed terms.
  Reloads do not restore generation permission. Changed terms stop admission.
- Optional JSON/tool controls appearing after a text model loads do not change
  an otherwise identical plain-text request. Selected controls and effective
  defaults/bounds remain checked.
- Runtime and public checkpoint-revision field names are normalized before
  preparation/quote pin comparisons. Actual readiness and immutable image/model
  checks remain required.
- That campaign retained the then-current frozen-corpus Research Auto policy.
  The later explicit user request supersedes it: ordinary Auto now selects the
  disclosed live Wikipedia profile. See [ADR0028](decisions/0028-live-research-auto.md)
  and the [research/activity follow-up](research-agent-activity-20261211.md).
  The original campaign's recorded routes and evidence remain unchanged.

Preparation reserves/spends zero credits. Existing admission, cancellation,
idempotency, safety, source access and settlement checks remain in force. The
controller still admits only physical A100s **0 and 4**, with one active cold
profile per card. Model loading is serialized, including one pending preparation
per workspace. See the [preparation runbook](cold-model-preparation.md).

## Actual main-web verification

All four passing cases used Alice's ordinary web composer with Model **Auto**
and one Create click. Each produced exactly one quote and one job. Text, image
and song each loaded their cold model once; video used the already ready profile.

| Task | Actual native result | Charged test credits |
| --- | --- | --- |
| Texts | Qwen3.5 9B; correct short answer; authoritative 24 input / 7 output tokens | 20 |
| Music | ACE-Step; submitted original English lyrics/style; 10.000-second PCM16 WAV, stereo 48 kHz | 50 |
| Images | FLUX.2 Klein; 256×256 PNG | 20 |
| Videos | Kandinsky native 720p; 1280×720, 121 frames at 24 fps, H.264/AAC MP4 | 225 |

Media rendered or played in the browser, downloaded bytes matched canonical
SHA256 values, and all three files passed an additional complete CPU FFmpeg
decode. These are technical functional checks; independent listening, lyric
fidelity, visual quality and accessibility acceptance remain separate.

The first cold-text preparation exposed the optional-control snapshot issue.
It reached ready but created no quote/job and spent no credits; its original
receipt and outcome remain preserved. The corrected cold-text case then passed.
An initial image attempt overlapped another client's pending preparation in the
same workspace and created no image preparation, quote or job. That original
request was preserved; a new bounded image case passed after reconciliation.
The other client's completed SD video is excluded from the four-case denominator.

Validation also passed 79 backend preparation controls, 48 real disposable-PG
SQL/HTTP controls, 46 focused Python cases (three separate existing live-scope
skips), 60 frontend helper cases, 11 actual App cases with intercepted HTTP,
the production web build and generated-contract checks. These suites overlap;
their counts are not a unique sum. The disposable database, volume and network
were removed; its tests made no main-database or GPU calls.

## Cleanup and repeated testing

After the original four outputs, postflight detected two unacknowledged private
worker payload deletions because a later cold switch had already stopped their
endpoints. The original exact endpoints were restored; both deletions were
acknowledged without generation, credit changes or deletion of saved user assets.
The added consumer guard waits for selected-device deletion before stopping a
peer and rechecks inside authoritative maintenance before activation intent.
Exact pinned original-endpoint recovery remains possible.

The first additional image job completed for 20 credits, but its planned text
preparation was refused by the existing limit of eight preparation requests per
workspace per hour, with no accepted preparation or text job. Its outcome remains
preserved. A bounded operator policy now permits 64 preparation requests per
workspace per hour on this matched `cpu-dev` installation; production remains
eight. Global/per-workspace pending and GPU/credit limits remain unchanged.

A second additional 20-credit image job supplied the final live guard check.
Five observations showed its original deletion pending, the image runtime still
running and the text preparation queued with no activation token or intent.
After cleanup acknowledged deletion, the same original preparation loaded text
and reached ready, creating no quote/job. All original image/song/video downloads
still matched their canonical hashes after model switching and payload cleanup.
The four functional canaries and these two additional image jobs remain separate
denominators. Native adapter/controller and working UI sources were unchanged by
the additive cleanup/policy changes; final guard validation used the final
consumer source.

## Test account and deployment

Alice's Alpha workspace received **60,000 additional development credits**
through one idempotent `billing.grant` operation, one balanced journal and two
postings. This is a test issuance, with no payment or fiat event. Production
pricing, purchase channels and spend limits were unchanged.

The balance was 60,025 after issuance. The four functional canaries consumed 315
credits. Two additional cleanup-check image jobs consumed 20 each; other client
activity consumed 275. The final verified available balance is **59,395**, with
zero held credits. No credits were charged for any preparation.

The main database applied migration042. A new source-bound seven-profile
inventory was published without replacing old inventories, and all 17 supervised
services were refreshed. The final private runtime file changed only its
inventory pointer and the
development preparation limit. Final postflight passed all fourteen
accounting/idle checks and all 17 services; no runtime purges or credit holds
remained. See the [sanitized verification summary](../../artifacts/verification/auto-native-20261211/summary.json)
and [source map](../../artifacts/verification/auto-native-20261211/source-map.json).

Private prompts, browser/session state, credentials, runtime inventory, database
records and generated media stay outside Git. Source, migrations, contracts,
regressions and sanitized evidence are published. GitHub CI repair/watching
remains skipped. Original model-quality, vendor, data, finance and fleet gates
remain unchanged.

To try the fixed composer, reload **http://localhost:5173**, choose Alice,
select a task, keep Model on Auto, enter a supported prompt and click Create.
Allow the displayed loading/processing stages to finish. Explicit cold models
continue to show Prepare model before Create.
