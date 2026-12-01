# AVRONE mission observatory — proposed evolution

The active Crow OS kernel is the source of truth; the frozen Avrone mirror is not changed.

The local Home Screen adds Swarm Studio: choose 1–8 registered agents, save a named group, dispatch a mission, observe actual ledger-backed member/sub-agent links, workflow statuses, tool names and denied delegation events. Group definitions survive restarts through the signed ledger. Changes to a selected agent definition require creating a new swarm. The existing fleet execution implementation is reused. No new tool grants are introduced. Model-driven delegation intersects child grants with its parent's effective tools; direct operator dispatch retains its separate semantics.

API: GET/POST /api/swarms, POST /api/swarms/{id}/dispatch, GET /api/missions, GET /api/missions/{job_id}. Dispatch returns a job ID, not a success claim. Observe returns at most the last 200 matching events (with digest and source), excludes raw tool data and model text, and refuses a broken ledger. It is observational, not a claim of private thought access or automated collusion detection. No external model provider, remote computer control, or cloud deployment is added.

Run `PYTHONPATH=src python -m unittest discover -s tests -p 'test_mission_observatory.py'` then `sh scripts/check.sh python`. This is a local single-user feature: do not expose the Home Screen to the internet without independent authentication, authorization, CSRF and sandbox review.

Next gates: mission cancellation/recovery, independently evaluated cross-agent coordination, external AVRONE Daemon event ingestion, model/tool isolation, production access controls.

Source registry: Crow OS ROADMAP.md (v0.8 custom agents, v0.14 fleet, v0.16.9 captured definitions); src/crow_os/runtime.py (fleet and spawn), src/crow_os/ledger.py (signed event chain); AVRONE Daemon repository README (runtime, event bus and tool integration). Test claims must be tied to the exact commit and CI run.

## Integrated hardening lineage

Core agent registry, model resolution, network safeguards, worker repair and request handling incorporate the reviewed changes from [Crow OS PR #10](https://github.com/doitupsolutions810-crow/crow-os/pull/10) (commit `07af8d0d76198367a79d6674ba907a103fc724b8`). Workspace infrastructure remains in its original PR. Combined changes require a fresh full CI run.

## Probe integrity follow-up

CI run 46666151598 had green unit jobs but three hidden probe failures (rounds 4, 7, 19). The follow-up refuses foreign-broker capabilities, keeps cross-process locks on a stable sidecar inode, reloads shared state before mutation, preserves redirect guard compatibility, and requires explicitly authorized trusted connector catalogs during agent creation. The runner now fails on reported incomplete probe counts as well as nonzero exits. Fresh CI is required for this follow-up.

Revision: foreign-lineage rejection is restricted to persistent brokers; stateless Ed25519 public-key verification retains its previous contract. CI caught the distinction and an undersized test-only HMAC key; both are corrected without removing tests.
