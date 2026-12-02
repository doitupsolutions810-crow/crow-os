# Platform Integration and Bootable Image Architecture

Status: engineering contract and implementation sequence. This document does not claim that a bootable ISO has already been built or that hardware has been qualified.

## 1. Canonical repository boundaries

The historical Avrone repository is a frozen mirror. Do not add new runtime work there.

| Repository | Canonical responsibility | Boundary |
| --- | --- | --- |
| [crow-os](https://github.com/doitupsolutions810-crow/crow-os) | Local OS control kernel: signed ledger, exact capabilities, role-checked jobs, file-space and local operator surface | Owns local admission and durable job state |
| [avrone-daemon](https://github.com/doitupsolutions810-crow/avrone-daemon) | Canonical AVRONE execution runtime, tools, squads, fleet and replayable events | Owns runtime lifecycle and execution receipts |
| [grok-bot-](https://github.com/doitupsolutions810-crow/grok-bot-) | Agent orchestration, model routing, MCP, browser and tool execution | Owns model/agent orchestration; no direct authority to bypass the OS broker |
| [great-scale](https://github.com/doitupsolutions810-crow/great-scale) | Mathematical contracts, residuals and cross-implementation parity | Supplies versioned verification functions, not production authorization |
| [control12-lattice-ops](https://github.com/doitupsolutions810-crow/control12-lattice-ops) | Policy lifecycle and deny-overrides-allow governance | Supplies policy decisions and promotion gates |
| [TrainLLM](https://github.com/doitupsolutions810-crow/TrainLLM) | Signing, provenance and model-evidence authority | Verifies signed evidence; signing keys stay outside agent containers |
| [living-intermediate-control-plane](https://github.com/doitupsolutions810-crow/living-intermediate-control-plane) | Federated control-plane and operator cockpit | Observes and coordinates; it is not the local root executor |

The old Avrone mirror is historical only. Do not treat a README cross-reference as proof that every related repository is currently accessible or deployable; validate each dependency at integration time.

## 2. Runtime ownership and trust flow

Keep one writer per state domain. Do not let Crow OS, Avrone Daemon and Grok-Bot independently mutate the same job database, event log, agent definition or capability registry.

1. An operator submits an intent to the local Crow OS control surface.
2. Control12 evaluates the policy. Deny overrides allow; missing, malformed or expired evidence means HOLD/DENY.
3. Crow OS creates the durable job and narrows the capability envelope for the assigned runtime.
4. Avrone Daemon owns task execution, agent lifecycle, tool dispatch and run receipts.
5. Grok-Bot supplies model routing and orchestration behind explicit, bounded tool grants. Agent instructions are data, never authority.
6. Great Scale checks applicable numerical invariants and returns versioned residual evidence.
7. TrainLLM or the configured signing authority verifies provenance and signs evidence. Signing secrets are never exposed to agents.
8. The control plane observes receipts and presents state. Production promotion remains a human-authorized action.

### Cross-service event envelope

All cross-repository messages should be versioned, bounded and idempotent. The shared envelope must carry:

- schema_version, event_id, trace_id, parent_event_id and an idempotency key.
- Issuer identity, actor/agent identity, audience, issued-at and expiry.
- Exact action and resource scope, requested capabilities and the policy decision.
- Payload digest, source commit(s), test/evidence references and provenance chain.
- Signature algorithm, key identifier and signature.

The signed body is canonical JSON: lexicographically sorted printable-ASCII object keys, compact separators, UTF-8-compatible strings escaped as lowercase \\uXXXX sequences, and safe integers only. Decimal measurements are transported as canonical decimal strings with an explicit unit/scale. This matches the existing Crow federation Ed25519 signer and is portable to Node and Python verifiers.

Receivers must validate issuer, audience, expiry, schema, size, signature, revocation and capability scope before acting. Public keys must be looked up from an operator-controlled trust registry; bind both the expected issuer and key ID during signature verification. A mathematically valid signature from an unknown key is not authorization. Duplicate event IDs must not repeat side effects. A child agent's grants must be a strict subset of its parent's. No service may infer ALLOW from a missing field.

Use authenticated service-to-service APIs (mTLS where deployed) and explicit adapters. Do not share SQLite files across machines or let multiple services write another service's tables. Prefer an outbox/inbox pattern with replay protection for asynchronous delivery.

## 3. Bootable OS: honest platform boundary

Crow OS is currently a Python application-level agent operating-system kernel and operator surface. It is not yet a Linux kernel or a completed installable distribution. The bootable product therefore consists of a supported Linux base plus a signed, reproducible Crow platform bundle.

### Initial target

Build a minimal x86_64 UEFI live ISO preview from the Fedora 45 bootc base first, then separately add an installable raw/QCOW2 or bootc-installer target. The Image Builder `generic-iso` type boots a live SquashFS filesystem; it is not itself a disk installer. Until an installed-disk target provisions an encrypted persistent data volume and migrates signing-key custody, state written under the live root may be lost at poweroff. Do not qualify the live ISO as a durable workstation install.

Boot sequence:

1. UEFI Secure Boot verifies the signed boot chain.
2. Linux boots the live root filesystem and systemd establishes minimal services.
3. The preview starts Crow OS from the live environment; writable state is not yet guaranteed to survive poweroff.
4. The future installed-disk path must unlock/provision the encrypted persistent data volume and verify it before application services start.
5. A local supervisor checks disk, memory, network, clock, model runtime and signing/verifier availability.
6. Crow OS starts as the local admission/control service.
7. Avrone Daemon starts as the execution service.
8. Grok-Bot, Ollama and optional GPU/browser services start only when configured and health-checked.
9. The cockpit becomes ready only after service health and ledger verification pass.

### Image contents and separation

- Base: kernel, firmware packages, systemd, networking, OpenSSH disabled by default, diagnostic and recovery tooling.
- Runtime: supported Python and Node runtimes pinned by lockfiles; Crow OS, Avrone Daemon and Grok-Bot installed as separately versioned services.
- AI: Ollama and model weights are optional post-install components. Image size must not depend on bundling multi-gigabyte models.
- State: encrypted persistent data for ledgers, databases, model cache, agent workspaces and logs; no mutable production state in the image layer.
- Execution: non-root service accounts, per-agent workspaces, bounded CPU/memory/disk, explicit network egress and an audited execution broker.
- Hardware: GPU drivers and acceleration are detected and enabled only when the exact device/driver combination is qualified.
- Recovery: known-good boot entry, health-gated update, rollback, backup/restore and a documented console recovery path.

Never mount an unrestricted host Docker socket into an agent. If compatibility requires a Docker API, mediate it through a narrowly scoped socket proxy or dedicated execution service with explicit allowlists. Agents never receive host root, signing keys or unrestricted host filesystem access.

## 4. Parallel implementation tracks

| Track | Work product | Required gate |
| --- | --- | --- |
| A — Kernel/control | Crow OS service packaging, health endpoint, durable state and restart recovery | Ledger verifies after restart; revoked capabilities stay revoked |
| B — Runtime | Avrone Daemon service unit, readiness/liveness, bounded shutdown and data migration | Crash/restart does not duplicate receipts or strand jobs |
| C — Agent plane | Grok-Bot isolated service, provider health, MCP/browser/tool grants | Model outage is visible; no authority escalation |
| D — Governance/evidence | Control12 policy adapter, signed event envelope, TrainLLM verification | Deny/HOLD on invalid, missing, expired or replayed evidence |
| E — Mathematics | Great Scale parity adapter and residual report | Cross-language parity and bounded numerical error |
| F — Image factory | Reproducible ISO build, SBOM, checksums and provenance | Same source/config gives traceable build; artifact boots in QEMU |
| G — Observability | Living Intermediate consumes receipts and health events | UI reflects source evidence; never invents ready/attested state |

Tracks can build independently against versioned contracts. Integration happens through pinned commit SHAs and compatibility tests, not by all branches silently tracking moving main.

## 5. Edge-test campaign

Run fast tests on every pull request, expensive real-service tests on protected integration branches, and hardware tests only on qualified devices.

- Boot: UEFI/BIOS mismatch, Secure Boot rejection, missing storage, interrupted update, rollback, corrupted image and recovery boot.
- Runtime: SIGTERM/SIGKILL, worker crash, duplicate dispatch, timeouts, partial shutdown, clock skew and disk-full.
- Storage: concurrent first start, SQLite WAL/SHM lifecycle, permission/umask profiles, backup/restore and integrity checks.
- Security: capability attenuation, parent revocation, wrong audience, expiry, replay, signature tampering, path traversal, SSRF, secret leakage and hostile tool output.
- Agents: recursive spawning, collusion, prompt-injected tools, malformed tool calls, model outage and budget exhaustion.
- Distributed: packet loss, partition, reconnect, duplicate/out-of-order events, stale replica, mTLS rotation and unavailable signer.
- Mathematics: boundary/degenerate inputs, NaN/Infinity, overflow, precision drift, parity across implementations and falsified residual claims.
- Evolution: patch isolation, dependency drift, non-deterministic tests, failed build, failed migration, rollback and stale evidence.

Every test records commit SHA, environment, seed, exact command, exit status, duration, artifacts and an immutable evidence reference. A test that did not run is SKIPPED/UNKNOWN, never PASS.

## 6. Promotion gates

No automatic production merge or deployment is authorized by this plan.

- PR gate: formatting, static analysis, unit tests, property/fuzz tests, schema compatibility and secret scan.
- Integration gate: all participating repository SHAs pinned; signed-envelope and API contract tests; real local service tests; failure/restart tests.
- Image gate: reproducible build metadata, SBOM, vulnerability scan, signature verification, QEMU UEFI boot, install/upgrade/rollback and restore tests.
- Hardware gate: explicit hardware matrix including CPU, RAM, storage, TPM/Secure Boot and GPU; no extrapolation from a hosted runner.
- Release gate: complete evidence bundle and human approval. Any missing test, invalid provenance, policy denial or unexplained residual keeps the release in HOLD.

## 7. Current known work and limitations

- Crow OS Mission Observatory PR #11 is a draft with a passing reported CI gate (92 passed, 1 skipped, 233/233 probes on Python 3.11 and 3.12). It is not merged.
- Grok-Bot has a passing live Docker/model/browser/council test run on its current main commit. Its Python test suite should be run as a separate PR gate, in addition to the Node suite.
- Avrone Daemon has documented failures in a previous full run involving concurrent SQLite WAL/sidecar initialization and generated master-prompt drift. Its scheduled agent campaign also has a report-publishing defect: parallel jobs attempt to pull/rebase/push shared generated reports. The publishing race can be removed independently; the WAL issue requires a reproducer-preserving fix and must not be weakened by relaxing file-security checks.
- A hosted CI success is not proof of a bootable ISO, real GPU acceleration, TPM integration or physical hardware recovery. Those require image and device-level tests.

This document is the integration contract for parallel implementation. Update it only when a corresponding implementation and evidence record exist.
