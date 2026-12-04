# Local encrypted PostgreSQL storage drill

`infra.encrypted_postgres_drill` is a bounded, explicitly invoked local storage experiment. Importing it and the default CLI create nothing. It does not connect to the application database, run model/GPU work, change existing cells, accept cloud terms or qualify production storage. This drill tests the same encrypted filesystem after a clean cold shutdown and reopen; it does not establish backup recovery, crash consistency, a regional failover, RPO or RTO.

Review its machine-readable plan first:

```sh
python -m infra.encrypted_postgres_drill
```

Execution requires an explicit new absolute private folder under an existing directory, Docker, the already installed pinned PostgreSQL17.6 image, host Psycopg and existing host `/dev/loop-control` and `/dev/mapper/control` character devices. The pinned image ID matches `tests/verification/owned_postgres.py`. Root reviews the source and plan before invoking:

```sh
.venv/bin/python -m infra.encrypted_postgres_drill \
  --execute-local --folder /absolute/private/new-nonce-drill
```

The separately reviewed local mount profile requires an explicit invocation flag:

```sh
.venv/bin/python -m infra.encrypted_postgres_drill \
  --execute-local --allow-local-mount-profile \
  --folder /absolute/private/another-new-nonce-drill
```

That flag requests `apparmor=unconfined` only for this new owned, nonprivileged local container. It is never set automatically after a blocked attempt, and previous blocked evidence remains blocked. Root reviews the requested plan/security context before choosing this local profile. It does not remove seccomp, expand capabilities, share host namespaces or alter any existing container/security profile.

The actual pinned base is Alpine3.22.2 with PostgreSQL17.6 and postgres UID/GID70. The build and inner process reject drift from this observed contract. The invocation builds a new nonce-tagged tool image from that exact local image, using `docker build --force-rm` to remove build intermediates even on failure. An early Dockerfile label binds subsequent intermediates and the final image to this nonce. It installs only the Alpine packages `cryptsetup`, `e2fsprogs`, `losetup`, `findmnt`, `mount`, `umount`, `openssl`, `device-mapper`, `python3`, `su-exec` and `coreutils` through the image's configured repositories. Alpine splits these utilities into separate packages; installing its empty `util-linux` package would not supply them. Required executable availability is checked during the build. The final tool-image digest and an `apk info -v` package-version inventory hash are recorded. Package versions are build observations, not a promise of a reproducible future repository.

The new container gets one CPU,1GiB memory/swap limit,128 PIDs, its own PID/IPC/mount namespaces, a private bridge and a PostgreSQL port published only on host127.0.0.1. It requests `SYS_ADMIN` and `MKNOD`, the two existing control devices, block-device major7 and the exact device-mapper block major derived from bounded `/proc/devices` metadata. The inner process independently verifies that major, and every mapped device is checked against it before use. This machine reports major252; a fixed253 rule would not authorize its actual mapper. No broad block-device rule is used. It never requests `--privileged`, a host PID/network/mount namespace, GPU devices, host module loading or host device creation. Docker's default profiles remain in effect unless the explicit local mount flag selects the reviewed AppArmor policy above; seccomp and no-new-privileges remain active. If the selected kernel/daemon/profile still denies the operation, the result is `BLOCKED`. There is no automatic privileged or unconfined retry. The encrypted mount exists only inside this container, with private bind propagation.

The private directory holds a new sparse768MiB backing file, an original64-byte random LUKS key, an independently random wrong key, a PostgreSQL password and a fresh local TLS CA. These secrets never enter stdout or the public summary. This is local file key custody, with `managed_kms_qualified=false`; it is not secret-manager/KMS recovery. PostgreSQL's server private key, PGDATA, WAL and server log reside on the encrypted filesystem. An explicit tiny tmpfs masks the base image's unused PostgreSQL volume declaration so no anonymous plaintext database volume is created.

The inner state machine performs these steps:

1. Snapshot mapped-loop metadata through bounded read-only `/sys/block/loop*/loop/backing_file`, offset, size-limit and device-number records, including loops without a device node in the container. Do not open/read or change foreign backing files. Create block-device nodes only in the container's private `/dev`, then attach its file using `losetup --find --show`. Before formatting, opening, mounting, closing or detaching, verify the loop association by the exact owned backing file. Use one fresh nonce mapper name and reject an existing mapper.
2. Format LUKS2 with AES-XTS512-bit key material and Argon2id, open it with the original key, create ext4 and mount with `nosuid,nodev,noexec`. `cryptsetup open --disable-keyring` passes the volume key directly to the dm-crypt table instead of the kernel-keyring path denied by ordinary container keyctl policy; it does not change LUKS2 encryption or relax seccomp. Record that transport choice, the actual LUKS UUID and metadata hash. Never use detach-all or a fixed unverified loop number.
3. Initialize PostgreSQL as UID/GID70 via the explicitly installed `su-exec`, with explicit `--encoding=UTF8 --locale=C`, and constrain TLS to1.3. The C locale alone can otherwise initialize SQL_ASCII and make Psycopg return SQL text as bytes. Both fresh and restored host checks require the exact UTF8 string encoding and PostgreSQL17.6 version; they never coerce bytes or relax identity checks. Generate a fresh local CA and a server certificate whose SAN includes localhost and127.0.0.1. Host Psycopg connects using `sslmode=verify-full` and the exact local CA. Verify the current connection's `pg_stat_ssl` record. Create a synthetic marker and a three-entry ledger whose sum is zero; hash their canonical SQL result and the cluster system identifier. Independently reject an unrelated CA, a mismatched hostname and a plaintext connection.
4. Wait for that host proof, then cleanly stop PostgreSQL, flush/unmount ext4, close the exact mapper and detach the exact loop. Reattach the original file without formatting it again. A wrong key must fail passphrase verification; the original key must reopen the same LUKS UUID. Mount and restart the existing database without `initdb`.
5. Repeat the host verify-full TLS and negative checks. Require identical SQL and cluster-identifier hashes, then cleanly stop/unmount/close/detach again. Require the complete foreign-loop inventory to equal its initial snapshot and verify the synthetic plaintext marker is absent from a bounded full backing-file scan. The absence scan supports the LUKS/filesystem evidence; it does not independently prove cryptographic strength.
6. Remove only the attested, stopped, nonce-labeled container after its inner storage cleanup is confirmed; then remove only its attested empty network. The private backing/key/evidence directory and the new tool image remain available for root's independent review and explicit later disposal.

`custody.json`, `inner.json`, private command/build logs and the host handshake receipts are private0600 files under a0700 directory. The public projection contains approved booleans, status/error codes, image/source/evidence hashes and an explicit scope. It omits credentials, DSNs, CA/key contents, host paths, loop/mapper names, container/network IDs and nonce identifiers. Root must independently review any public artifact before publishing it.

An unknown acknowledgement is reconciled only against the exact nonce label/name/image/bindings or the exact owned backing-file association. A failure requests the inner state machine to unwind and waits; it does not force-kill, force-unmount, detach a foreign loop or claim a missing CUDA receipt. A stopped executed container is retained if its inner cleanup is unconfirmed. Preserve that private journal for explicit operator reconciliation; never run broad `losetup -D`, mapper teardown or `docker rm -f` commands. `PASS` requires native LUKS cold-reopen evidence plus complete owned cell/network/storage cleanup. `BLOCKED` and failed attempts remain excluded from acceptance.

Pure tests use mocked metadata and temporary regular files:

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  infra/test_encrypted_postgres_drill.py -p no:cacheprovider
```

No native LUKS, database, TLS, Docker or host-kernel result is implied by those tests. Actual execution remains root's separately reviewed action. Even a passed local drill retains `production_eligible=false`, `managed_kms_qualified=false` and `cloud_storage_qualified=false`.
