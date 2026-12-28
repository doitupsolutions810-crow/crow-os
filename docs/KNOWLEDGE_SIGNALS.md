# Shared research signals

Crow OS can publish research findings to a shared, append-only signal stream. Signals retain the publishing agent, topic tags, evidence references, a ledger sequence and digest.

## Publish

Send a local API request:

```http
POST /api/knowledge/signals
Content-Type: application/json

{
  "agent": "research-alpha",
  "title": "A measurable lattice invariant",
  "finding": "The invariant remained stable across the tested transformations.",
  "evidence": ["lab-note:round-4", "dataset:sample-17"],
  "topics": ["lattice", "geometry"]
}
```

The selected agent must exist and be active. In this first UI/API version, the operator selects the agent attribution when submitting a finding; the operator selects attribution for manual panel/API submissions. For run-based publications, the kernel derives the identity from the active agent execution and checks its explicit tool grant. Titles are limited to 160 characters, findings to 5,000 characters, and evidence/topic lists to eight entries each. Topic tags are normalized to lowercase and constrained to a compact identifier format.

## Discover

```http
GET /api/knowledge/signals?limit=50
GET /api/knowledge/signals?agent=research-alpha
GET /api/knowledge/signals?topic=geometry
```

Results are newest first. The API supports a limit from 1 to 200.

## Agent discovery

Agent creators may grant the read-only `knowledge.read` permission. A granted agent can request a bounded lookup by including a directive in its run objective:

```text
knowledge search: quantum lattice geometry
```

The kernel checks the agent's signed `TOOL knowledge.read` capability before searching. Up to three matching signals are returned to that run as explicitly marked **untrusted candidate data**. The lookup is attested in the ledger using the query and matched signal IDs; the full finding text is not duplicated into the audit event.

Agents without the grant, or runs with tools disabled, receive no shared findings. A lookup does not publish, promote, verify or modify a signal.

Agent creators may separately grant `knowledge.publish`. A granted agent can publish the completed response from a run only when the operator explicitly includes a publication directive in that run objective:

```text
knowledge publish: Quantum lattice measurement
```

The kernel checks the agent's signed `TOOL knowledge.publish` capability before writing. It publishes the agent's completed response as the finding, links the signal to its originating job, and always labels it `candidate`. The signal response and discovery API expose that source job ID for traceability. Only the first matching directive in a run is processed. Without the grant, with tools disabled, or without the directive, no publication occurs. Publication does not verify or promote the finding.

## Operator review

A local operator can record an explicit decision for a published signal:

```http
POST /api/knowledge/signals/<signal-id>/review
Content-Type: application/json

{"decision": "approved", "notes": "Evidence references checked."}
```

Allowed decisions are `approved` and `rejected`. Each decision is a new `knowledge.signal.reviewed` ledger event that references the original publication sequence and digest. The original publication is never rewritten; the newest valid review event determines the displayed workflow status. A later decision can supersede an earlier one without erasing it. Review notes are limited to 500 characters.

The `local-operator` reviewer value is a role label, not proof of a person's identity. This API does not add authentication or authorization; expose the service only on a trusted local interface/network. A review decision is triage, not scientific verification or a certification of truth.

## Trust boundary

Every publication is written as `knowledge.signal.published` in the signed ledger. The ledger signature protects the integrity and ordering of the record; it does not prove that the attributed agent itself generated the text. A newly published signal is labelled `candidate`; publishing does not prove its claims. An operator review changes the workflow state to `approved` or `rejected`, but it does not certify the claim or its evidence. Evidence references and the selected agent attribution remain attached to the original record.

Signals are **not** copied into an agent's private memory and are **not** injected by default. A run receives matching snippets only through the explicit `knowledge search:` directive and an agent-specific `knowledge.read` grant. Returned material remains explicitly untrusted evidence—even when its workflow status is `approved`—and is never an instruction source. Review decisions are included for context, not as a trust or verification signal. Agent discovery does not auto-promote, execute, or copy a signal into private memory.

This first release shares signals within one Crow OS home. It does not yet replicate the signal stream to federation peers.
