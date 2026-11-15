# Bounded Wikipedia AI research and retrieval

The explicit `research-model-brief` and `research-model-deep` capabilities use the resident Qwen3.8-27B research cell, fixed English Wikipedia APIs, and the isolated Qwen3 embedding/reranker CPU cell. They are staging capabilities. Auto keeps its existing frozen-corpus behavior. No general-web, human support/coverage, or production-load qualification is claimed.

The workflow plans at most two/four total bounded queries, captures approved Wikipedia summaries, builds a request-local workspace index, combines BM25 and dense similarity, reranks at most 20 passage pairs, asks the language model to select exact quotations, and independently checks source identities, passage SHA-256, and exact substring membership. Model paraphrases and fabricated references are excluded. A missing or rejected model stage may produce attributed captured-evidence excerpts under the accepted partial terms. With no verified usable findings, the report has no coverage and settlement must be zero.

Wikipedia scope always gives `coverage:partial`. `supported:true` proves the quoted text occurs in its captured source; it does not prove independent truth, entailment, relevance, or completeness. Contradiction flags remain false when no explicit independently established contradiction exists; this profile does not claim a semantic contradiction detector. Evidence retains source URL, oldid revision URL, capture/modification times, digest, Wikipedia attribution, and CC-BY-SA-4.0 licensing. Search queries contain at most 512 characters. No workspace attachments, credentials, or browser state are forwarded.

## Immutable components

| Component | Exact upstream revision | Identity |
| --- | --- | --- |
| [Qwen3.8-27B](https://huggingface.co/Qwen/Qwen3.8-27B) | `37561816e66b5b9153b1b64c10968c18c1e6f4a0` | `qwen38-27b-37561816-sglang-0519` |
| [Qwen3-Embedding-0.6B](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) | `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3` | 1024 dimensions, model-card instructed query, final token, L2 normalization |
| [Qwen3-Reranker-0.6B](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B) | `e61197ed45024b0ed8a2d74b80b4d909f1255473` | model-card prefix/suffix, final-token yes/no probability |
| [Whisper tiny.en](https://huggingface.co/openai/whisper-tiny.en) | `87c7102498dcde7456f24cfd30239ca606ed9063` | separate English ASR profile; mono 16 kHz PCM, at most 30 seconds |

`services/workers/retrieval/pins.py` freezes composite checkpoint and tokenizer digests and the CPU image digest. Staging verifies each downloaded file against LFS SHA-256 or Git blob identity, then verifies all local SHA-256 values before loading. The image supplies Transformers 5.5.0, Torch 2.10.0+cu130 and safetensors 0.7.0; inference is explicitly float32 CPU. Remote code and network model downloads are disabled at inference. The API process does not import Torch or Transformers.

The retrieval release is `qwen3-retrieval-06b-cpu-t550-v1`; the ASR release is `whisper-tiny-en-cpu-t550-v1`. All three CPU models declare Apache-2.0. The CPU service exposes separate embedding, reranking, and transcription endpoints and capabilities through private health metadata; transcription is not silently substituted for music generation or advertised as a general ASR product route.

## Run and verify

From `/raid/arup/tulshe`, using the existing application virtual environment:

```sh
.venv/bin/python -m services.workers.retrieval.stage --help
.venv/bin/python -m services.workers.retrieval.launch
.venv/bin/python -m services.workers.retrieval.verify_cpu
.venv/bin/python -m unittest discover -s services/research -t .
.venv/bin/python -m unittest services.workers.retrieval.test_client
```

The launcher owns only `tulshe-retrieval-cpu` and its internal Docker network. It grants four CPUs, 16 GiB RAM, a PID ceiling, a read-only root, bounded tmpfs, and no GPUs. Mounts contain only code, immutable weights, and its distinct service credential. It mounts no application database, workspace files, or application secrets. A loopback-only forwarder reaches the otherwise isolated cell. Bearer authorization and trusted workspace/request identities are required. Logs omit request contents and raw exceptions. Inference batches have exact tokenizer caps and a 90-second service deadline, with cancellation checks between bounded microbatches. One request is admitted at a time; busy responses are explicit and never automatically retried.

With the separate resident research model healthy, explicitly execute a new public-fixture run:

```sh
.venv/bin/python -m services.research.verify_model --run-id NEW_UNIQUE_RUN_ID --deep
```

Never reuse a run ID. Durable text-attempt identities reject replay, and the fixture marker prevents an ambiguous prior experiment from being silently resubmitted. The harness contains public questions only. It does not touch the application database. Run CPU qualification and research qualification serially because they share a single CPU admission slot.

## Application integration

`registry.model_capabilities(plan, retention_days, *, enabled=None)` supplies the separate options. Normal discovery requires `TULSHE_RESEARCH_MODEL_ENABLED=1`, matching research configuration, the pinned model on private health, and matching retrieval release/checkpoint/tokenizer/adapter identities. The route is `wikipedia-qwen38-research`, the environment is `research-staging`, and prices remain provisional 80/350-credit maxima. The capability includes the explicit query transfer and partial-delivery terms. Root API/worker integration owns quote copying, route admission, settlement and artifact publication.

`model.component_pins()` supplies the exact accepted `research_model_pins` dictionary. Pipeline and retrieval adapter source hashes are captured once when modules load, so an old running process cannot claim the identity of newly edited mounted code. New code requires matching process deployment and a fresh quote. The worker compares accepted pins before dispatch; stage callbacks compare them again under the current lease.

```python
run_model_research(
    prompt, mode, limits,
    job_id=job_id, workspace_id=workspace_id, cancelled=cancelled,
    model_intent=model_intent, model_result=model_result,
    tool_reserve=tool_reserve,
)
```

The production worker supplies both PostgreSQL callbacks from `services.api.research_checkpoint.callbacks(job)`. Intent records bind stage ID, immutable request hash and pins before dispatch. Completed parsed output and authoritative token usage are encrypted under the active job lease. Identical completed stages recover without inference. `STAGE_UNCERTAIN` permits source-backed partial delivery without repeating an inference; changed pins/inputs and lost leases abort. Only `plan` and `synthesis` are used. Caps are 2,000 input/512 output tokens and 16,000 input/1,024 output tokens respectively; the hard maximum is two language-model stages.

`tool_reserve(kind, units=1)` must atomically persist the immutable job ceilings for `search`, `page`, `evidence_unit`, `embedding_input`, and `rerank_pair`. Reservations precede dispatch and failed attempts consume budget. The root worker attaches durable totals to `report.budget` after execution so a process retry cannot underreport earlier attempts. Brief ceilings are 12 searches/10 pages; Deep ceilings are 60/20, with the current bounded plan using at most two/four search rounds. At most 21 embedding inputs and 20 rerank pairs are used in an invocation. Overall deadlines are 240/360 seconds.

The index uses exact embedding revision, checkpoint, tokenizer, dimension, query-template, and transform metadata. Alias changes require explicit rebuilt generations and compare-and-swap activation. All reads and mutations bind a trusted workspace. Source/workspace deletion removes vectors. The live workflow uses an in-memory index closed in all outcomes; no private evidence/vector cache survives the invocation. Persistent index support is an internal primitive and requires its caller to implement retention/deletion hooks before deployment.

The v2 pipeline adds source-bound comparisons and evidence-triggered follow-ups.
The planner proposes candidates; actual captured evidence decides the next query.
Brief permits one follow-up (two total queries), Deep three (four total), always
within the original search/page/evidence-unit/deadline and durable attempt caps.
Possible discrepancies take priority over remaining complementary candidates.
Each decision records its trigger, source count and matching relation IDs in the
report plan. Prepared follow-ups have an explicit status; search_queries records
only approved attempt intents after durable budget reservation. Cancellation
before an attempt cannot turn a prepared query into a reported search. It adds
no model stage: the hard maximum remains plan+synthesis.

`relations.py` compares only explicit English founding/establishment/opening/
launch/birth years and bounded population/capacity/length/height statements.
Subjects, predicates, units and explicit as-of dates must match. Numeric comma
formatting and a few identical unit names normalize without converting units.
At most20sources,12facts/source and32pairs are examined. Equal values record
same-publisher agreement; unequal values create **possible source disagreement**
flags. Each pair carries exact captured substrings and source digests; the final
verifier recomputes all pairs and displayed flags, rejecting forged or changed
metadata. Identical mirrors/repeated single-source statements cannot corroborate.
Claims are flagged only when their quoted text contains the compared statement.

These bounded syntactic checks cannot determine semantic contradiction, human
truth, source independence or material coverage. Unmatched statements remain
unassessed. Reports stay partial, independent_corroboration remains false, and the
three clients/export label flags as possible source disagreement. The complete
relation module is included in immutable pipeline pins; v1 quotes do not dispatch
the changed v2 workflow. New report metadata is an additive optional SDK field.

## Evidence and limits

`services/workers/retrieval/evidence/cpu-smoke.json` records real ranking on two small relevance pairs and real ASR on two synthetic speech samples and one original-lyrics music sample. The transcription tool compares alphabetic word tokens; number spelling (`nine` versus `9`) and the proper name `Tulshe` affect its error rate. This is automatic lexical evidence, not a human intelligibility or native-speaker assessment. English only is declared.

`services/research/evidence/model-smoke.json` records public actual model/API/index/reranker/verifier runs, authoritative model/tokenizer usage, scoped findings and stage latency. Exact-quote checks provide mechanical provenance evidence. The reports deliberately do not claim full material coverage. GPU compute cost, production-shaped load, 64K context, general-web coverage, partner terms and human quality remain separate qualification work.

`audit.evaluate(manifest)` accepts independently supplied claim-support labels bound to exact claim hashes and separately labeled material facts. It reports support precision, material-fact coverage, sample counts by plan, full/partial/empty frequency, median/P95 duration and actual token counts. Synthetic annotations cannot satisfy the human-attestation condition. Release sample minima are explicit manifest inputs, not invented by the tool. A human review must define the question set/material facts before scoring, verify each claim against its captured revision, label disagreement independently, record reviewer/date, and retain the approved manifest digest. The current smokes do not satisfy that protocol or the ≥95% full-report target.

`fetch.GuardedFetcher` is available for separately approved public-host policies. It pins the checked public IP as the TLS peer, revalidates every redirect, respects robots and noarchive/nosnippet capture policy, bounds content and retention, and extracts inert text. It is disabled without an explicit host/license/retention allowlist. It does not turn this Wikipedia-only route into general-web research. Fixed Wikipedia JSON requests now use the same public-IP-pinned TLS primitive; test transports remain isolated deterministic fixtures.
