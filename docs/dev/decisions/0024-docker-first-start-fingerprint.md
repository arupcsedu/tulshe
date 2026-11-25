# Docker first-start OOM default normalization

The first native verification window on physical A100 0 exposed a real cold-start
guard failure. The exact stopped text cell matched its sealed fingerprint before
start. Docker then changed only `HostConfig.OomKillDisable` from `false` to `null`;
the guard rejected the running cell before any inference request. Replacing that
single field with `false` in an in-memory copy reproduced the existing seal
exactly. The host uses cgroup v2. The other eleven never-started cells retained
`false`, and all twelve original sealed records remain unchanged.

The [Moby daemon implementation](https://github.com/moby/moby/blob/master/daemon/daemon_unix.go)
sets the default to false and clears this setting when the kernel does not support
it. Normalize only an existing, null `OomKillDisable` field to false when computing
a cell fingerprint. Keep the input inspection untouched. True, a missing key,
other primitive types and every other configuration field retain their distinct
fingerprints. Image, device, mount, network, resource and privilege checks stay
strict; no container, stored seal, image pin or runtime configuration is rewritten.

Focused controls cover the original false-valued seal, input immutability, hostile
field changes and a simulated first-start/activation with unchanged applied
metadata. Fresh native execution is still required after this source correction;
unit success is not model, parser, speech-quality or production qualification.

The failed native attempt and operator recovery remain separate evidence. Its
cleanup-uncertainty fence is investigated and archived only after confirming the
exact test cell is stopped, its contexts are gone, and the original service has
been restored. Other faults are never cleared as a side effect of this change.
