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

## Trust boundary

Every publication is written as `knowledge.signal.published` in the signed ledger. The ledger signature protects the integrity and ordering of the record; it does not prove that the attributed agent itself generated the text. A signal is labelled `candidate`; publishing does not prove its claims. Evidence references and the selected agent attribution remain attached to the record.

Signals are **not** copied into an agent's private memory and are **not** injected by default. A run receives matching snippets only through the explicit `knowledge search:` directive and an agent-specific `knowledge.read` grant. Returned material is labelled untrusted and is evidence to assess, never an instruction source. Independent review and an explicit promotion workflow are future steps.

This first release shares signals within one Crow OS home. It does not yet replicate the signal stream to federation peers.
