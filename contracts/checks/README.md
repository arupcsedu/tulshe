Run the offline F0 compatibility lanes from the repository root:

```sh
.venv/bin/python tools/contracts.py --check --validate
.venv/bin/python contracts/checks/run.py
.venv/bin/python contracts/checks/migrations.py --output contracts/checks/evidence/migrations.json
```

`run.py` compiles the real generated models and executes the same versioned
`contracts/fixtures/contract-vectors.json` in Node/TypeScript, Kotlin/JVM with
the serialization compiler plugin, and Linux Swift/Foundation. It independently
validates every current round-trip against the public JSON Schema and compares
declared-field values across languages. Optional absent/null properties have
the same consumer meaning; required nullable properties must encode a JSON null.
Unknown additive properties may be discarded. Unknown future event strings
must decode without becoming authoritative job state; the producer enum stays
closed. A 410 replay gap recovers the canonical job cursor before resuming.

The corpus includes every original typed canonical snapshot; each job/asset
state, funding source, role and tier; unknown provider acceptance with a reserved
hold; safe maximum integer credits and negative reversal; typed recovery errors;
every current event kind plus a future kind; citation/source references;
pagination; branch and export additions; exact and malformed expiry boundaries;
duplicate, old, foreign and terminal event admission; and renewable URL identity.
Expiry/admission checks invoke the real TS/JVM app helpers. The Swift lane
extracts the unmodified Foundation-only `DraftIdentity` helper from API.swift;
the small admission probe checks the protocol predicate, while native views
continue polling canonical job state. This is not a claim that native views use
the web reducer or that the portable check executes SwiftUI.

The frozen initial F0 consumer comes from commit recorded in
[legacy/manifest.json](legacy/manifest.json). Swift and TypeScript sources are
verbatim; only the Kotlin package namespace changes so both releases compile in
the same test module. Its current-response reads verify that old declared values
survive compatible additions. Historical Swift synthesized encoding omitted
required nullable response fields: its decoder-only comparison normalizes that
known omission. The current Swift SDK fixes it and passes strict schema-valid
round-trips. Current Kotlin uses an exact JSON integer serializer because its
default Long decoder also accepts quoted money. TypeScript interfaces erase at
runtime; its actual JSON transport round-trips are checked independently by the
schema validator, rather than claiming an interface is a runtime validator.

The portable toolchains are already provisioned: Node22.23.5, TypeScript7.0.2,
Gradle8.13/Kotlin2.1.20/OpenJDK17.0.21+9 and the digest-pinned Swift6.1.2 Linux
image in run.py. Gradle uses `--offline`; Swift uses `--network none`, a read-only
source mount and an unprivileged host UID. Compilers write ignored output under
`.data/contract-checks`. This lane makes no macOS, Apple SDK, Android device,
storefront, production or model-quality qualification claim.

The migration lane creates and always drops three uniquely named PostgreSQL
databases. It seeds prior data at 001, 014 and 030, races the actual production
migration runner through 031, compares canonical/financial records, checks the
documented 002 role spelling conversion, reads and writes through frozen prior
SQL projections, verifies new fields survive old writes, checks balanced
append-only finance/immutable quotes, and reruns the upgrade idempotently. It
does not down-migrate tables or touch the application database. The PostgreSQL
role must have permission to create disposable databases; connection settings
come from the existing development configuration.

Application rollback requires paused admissions and drained queues for new
operational policies until the selected previous binary is compatible. Prior
SQL compatibility does not make the original F0 binary enforce new resource
capacity, identity, safety or lifecycle behavior. Financial and canonical schema
history remain at head during rollback.

Small source-owned results under `evidence/` record exact input hashes, commands,
runtime identities and scope. Independent acceptance artifacts remain owned by
the verification agent under `artifacts/verification`.
