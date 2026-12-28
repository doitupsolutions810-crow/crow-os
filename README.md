# Crow OS

A personal agent operating system, built as the consolidated form of the
Crow / DoItUp experiments audited on 2026-11-15.

The audit's conclusion drives the design: the agent runtime was becoming
real, while the trust layer was becoming a description of itself. Crow OS
inverts that priority order:

1. **Trust verifies itself.** The ledger is append-only, hash-chained and
   sequence-checked; verification runs in the test suite and CI from day
   one. A missing ledger is an error, never a silent green.
2. **Capabilities bind exactly.** A right names a method and a resource.
   A `GET` right can never satisfy a `DELETE` requirement. Revoking a
   parent revokes its whole lineage. Rate limits are keyed by lineage, so
   attenuation cannot reset them.
3. **Work completes by role, not by count.** A job advances only when the
   role that owns the current step signs off. Ten identical events from
   one role complete nothing.
4. **State survives restarts.** Jobs and events live in the ledger on
   disk, not in an in-memory map.
5. **One source of truth.** One kernel, one ledger format, one capability
   model. No diverged generations.

## Layout

- `src/crow_os/ledger.py` — strict attested ledger
- `src/crow_os/capabilities.py` — capability broker (HMAC dev signer;
  Ed25519 signer interface is the production swap)
- `src/crow_os/workflow.py` — role-checked job chain
- `src/crow_os/runtime.py` — kernel tying ledger + capabilities + workflow
- `src/crow_os/server.py` / `home.html` — local API and agent profile interface
- `src/crow_os/knowledge.py` — provenance-preserving cross-agent research signals
- `src/crow_os/signers.py` — HMAC dev signer + Ed25519 production signer
- `src/crow_os/llm.py` / `worker.py` — Ollama client and the
  capability-gated LLM worker (v0.2)
- `src/crow_os/cli.py` — `crow` command line

## Shared research signals

Crow OS exposes a signed, candidate-only research signal stream. Agents can be granted read-only discovery and separately granted explicit candidate publication; findings retain their source agent/job and are never silently copied into private memory. See [the signal API and trust boundary](docs/KNOWLEDGE_SIGNALS.md).

## Agent profiles

Custom agents expose Overview, persistent Memory, and Activity & logs tabs. Memory is read-only in the profile; run transcripts are loaded from the existing signed workflow/ledger transcript endpoint. See [Agent Profile documentation](docs/AGENT_PROFILE.md).

## Governed AVRONE runtime

Crow OS can dispatch to the external AVRONE daemon without handing the
credential to an agent. The operator configures the endpoint and admin token;
Crow OS mints and consumes a one-use \`EXECUTE runtimes.avrone\` capability
before making the request. The remote run ID and answer digest are written
to Crow OS's signed append-only ledger, and the local workflow advances only
after ledger verification.

Configure these environment variables on the Crow OS server:

\`\`\`bash
CROW_OS_AVRONE_URL=http://host.docker.internal:8710
CROW_OS_AVRONE_ADMIN_TOKEN=<same strong secret configured on AVRONE>
CROW_OS_AVRONE_ALLOW_INSECURE_HTTP=true  # only on a trusted private Docker network; prefer HTTPS
CROW_OS_AVRONE_TIMEOUT_SECONDS=900
\`\`\`

The AVRONE daemon must listen on an interface reachable from Crow OS and be
configured with \`AVRONE_PUBLIC_ACCESS=admin\` and the matching
\`AVRONE_ADMIN_TOKEN\`. Restrict that listener with a host firewall or private
network policy. Do not use unauthenticated access or \`AVRONE_PUBLIC_ACCESS=all\`.
Crow OS rejects non-loopback plain HTTP unless the operator explicitly opts
into it, refuses redirects, caps response size, and never sends the credential
to a URL provided by an agent.

Use the Chat model selector's **AVRONE · squad** or **AVRONE · deep** option,
or call the local API:

\`\`\`json
{"objective":"Review the deployment and report concrete risks","mode":"avrone","avrone_mode":"deep"}
\`\`\`

For a live end-to-end check, run `python3 scripts/verify_avrone_live.py` from
the Crow OS checkout with the Crow OS endpoint/token variables configured. When
running inside the Grok Bot container, the verifier can use the existing
`AVRONE_URL` and `AVRONE_ADMIN_TOKEN` variables as aliases; it does not print
either secret. For a local `host.docker.internal` HTTP bridge only, pass
`--allow-insecure-http` for this one invocation. The verifier refuses that
switch for every other host and exits non-zero unless it receives a real remote
run ID, both dispatch receipts, a matching artifact digest, and a valid signed
ledger.

The HTTP API returns a normal Crow OS job ID. Open that job to inspect its
\`avrone → governance\` steps, final artifact, and signed dispatch receipt.

## Run

```bash
PYTHONPATH=src python3 -m crow_os demo --home /tmp/crow-home
# LLM-backed run (local Ollama; model via --model or CROW_OS_MODEL,
# default qwen2.5-coder:32b; endpoint via --ollama or OLLAMA_HOST):
crow --home /tmp/crow-home run --objective "build the OS"
PYTHONPATH=src python3 -m crow_os verify --home /tmp/crow-home
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Status: v0.2 — kernel + Ollama worker behind the capability gate. Deliberately small — the kernel proves the trust
invariants first; LLM agents, fleet dispatch and federation plug in
behind the same capability and ledger contracts.

Integration status (2026-12-24): Crow OS workspace hardening PR #10 has been merged into `main`. This AVRONE adapter branch now targets `main`; its pull-request checks validate the integration against that production base.
