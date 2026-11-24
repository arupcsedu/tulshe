# MCP browser Node runtime — November 24

Source `88278aa2013b26b11750f7f1c900f80eb5e24532` fixes the MCP browser
fixture's Node lookup. The prior
[push failed](https://github.com/arupcsedu/tulshe/actions/runs/45477573836)
before MCP browser startup because it required a checkout-local Node binary.
GitHub's setup-node action supplies the same pinned version through PATH.

The fixture now selects PATH Node first, with the existing local pin as a
fallback only when PATH has no Node. It resolves an absolute executable path,
requires exact `v22.23.5` through a five-second version probe, and checks before
creating fixture folders, database schemas or processes. Vite and Playwright
use that same executable. The resolver downloads nothing and changes no PATH.

The 14 new CPU cases cover PATH-only clean checkouts, the existing local
fallback, relative entries and spaces, wrong versions, absent/unusable files,
timeout, nonzero exit and disappearance. Together with two unchanged browser-lane
guards, the focused packet passes 16 cases. The complete CI/contract safeguard
packet passes 357 cases: 315 CI and 42 contract cases, with zero failures, errors
or skips and 1,930 committed source files unchanged. These counts overlap.

The actual isolated MCP CI wrapper passes its original 14 milestones on committed
source. It uses the real pinned Node selected through PATH, actual Chromium,
PostgreSQL, SDK HTTP and ordinary worker. Supplier HTTP remains MockTransport;
media is a predetermined CPU-generated, fully decoded clip. One completed and
one cancelled job retain their original supplier operations, 124 credits charged,
124 released and zero held. Exact schema, process, SDK-client, gateway and
three-port cleanup and the owned CPU database disposal are verified. No model,
GPU, paid provider, customer-job or native qualification is implied.

The first local database setup is retained separately: PostgreSQL was healthy,
but its internal Docker bridge did not expose the requested loopback port.
No schema or browser test ran in that setup. Correcting only the owned fixture
bridge enabled the acceptance run; it is not an application fix or a discarded
browser failure. A separate private orchestration attempt stopped before CI/config
import because its absolute script path lacked the project import root. That
runner-only correction and original failed log are preserved; no application
test had started in either preparation attempt.

The original failed d911831 receipt is preserved verbatim. It proves 3,559 Python
passes, seven skips and seven deselections, 428 web tests/build, seven Chromium
cases through calculator, 22 public journeys, seven migration prefixes, 53 audit
checks and the exact pinned FFmpeg GitHub download. Calculator passed 17
milestones with seven actual closed Temporal histories, zero open histories,
one timer and eight activities independently verified by the runner. Five scoped
diagnostic directories, source/log/ZIP hashes and shared Docker cleanup pass.
MCP acceptance and its campaign cleanup were not established by that failed run.

The [evidence packet](../../artifacts/verification/ci-node-runtime-repair/)
separates these results. The exact metadata push following this snapshot still
needs its complete hosted result, including all eight Chromium tests and the MCP
canonical accounting/cleanup checks. Older passing or partially passing heads
cannot qualify it.

Production app/MCP service, web product, public contracts/SDKs, migrations,
prices and runtime configuration remain identical to deployed `108a137`; no main
restart is required. The deployment observation remains dated November 24 at
18:05:59 UTC. Only physical A100s 0 and 4 are configured. Native verification
requires a fresh availability check and the existing admission/fault fences;
this repair does not issue or install parser/model attestations.

The audit remains 193 rows: 145 implemented, 47 partial and one superseded.
Native, approved-source, compatible media/training, policy, human, managed
platform, fleet and measured kernel/fiat prerequisites remain separate.
iOS/Android-dependent acceptance stays excluded. See the
[execution queue](execution-queue.md).
