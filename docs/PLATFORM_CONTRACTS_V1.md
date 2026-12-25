# Platform Contracts v1

This repository owns the language-neutral schemas used by Crow OS, AVRONE and Grok Bot. Runtime implementations may store data differently, but cross-runtime messages must preserve these contract fields and must reject unsupported major versions.

## Contract set

| Contract | Schema | Primary purpose |
|---|---|---|
| Execution envelope | `schemas/execution-envelope-v1.schema.json` | Traceable, delegated, bounded jobs across runtimes and machines |
| Agent memory record | `schemas/memory-record-v1.schema.json` | Agent memory with source provenance, confidence and sensitivity |
| Model evaluation | `schemas/model-evaluation-v1.schema.json` | Reproducible model benchmark records |
| Asset reference | `schemas/asset-reference-v1.schema.json` | Content-addressed image, audio, video and document assets |

## Execution envelope

Every new Crow OS workflow job now includes an `execution` object inside the existing signed `job.created` ledger event. The old top-level `job_id`, `objective` and `chain` fields remain for existing readers. A trace ID is generated for every job. Delegation, selected agent/runtime/model, resource bounds, deadline, idempotency key and non-sensitive metadata can be added by callers.

The envelope is not an authorization grant. Capabilities and signatures remain the source of authority. An idempotency key is a correlation/deduplication hint; a receiver must still persist and atomically enforce replay protection.

## Memory provenance

AVRONE's existing JSONL memory remains backward compatible: legacy records without `memory_version` are interpreted as legacy v0. New v1-aware writers should include a stable record ID, source, confidence and sensitivity. Foreign memory must preserve its originating node/agent and may never overwrite local namespaces. Secret values must not be copied into provenance metadata.

## Model evaluations

An evaluation records suite and protocol along with model availability, score, stage results, duration and optional latency/hardware context. Do not compare scores across different suites/protocols as if they were a single leaderboard. A missing or unavailable model is a result, not a zero-quality inference.

## Asset references

Multimodal payload bytes should be stored in controlled asset storage. Events, memories and job outputs should carry the asset ID, content SHA-256, media type and bounded size rather than duplicating large binary data in ledgers. Storage URIs are references, not permissions; every read still requires an owner/access check.

## Versioning and compatibility

- Additive optional fields are allowed within v1.
- Unknown or malformed execution-envelope fields are rejected by the Crow OS v1 validator.
- A reader must not silently reinterpret a newer major contract version.
- Legacy memory rows remain readable; migration is lazy and non-destructive.
- No credential, bearer token, API key or private key belongs in any contract.
- Keep fixtures and schema tests in CI. Cross-repository adapters must include round-trip and hostile-input tests before using a contract for real dispatch.
