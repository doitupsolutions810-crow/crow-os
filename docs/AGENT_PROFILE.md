# Agent profiles: memory and activity

Each custom agent profile exposes three views:

- **Overview** shows its model, grants, routines, notification preference and instructions.
- **Memory** reads the agent's existing persistent memory file using `GET /api/agents/{agent_id}/memory`. The UI is read-only; it does not rewrite, compact or delete memory.
- **Activity & logs** filters `GET /api/jobs` to jobs whose first chain member is the selected agent. Opening a run requests `GET /api/jobs/{job_id}/transcript`.

Transcripts are reconstructed from the workflow record, agent outputs and signed ledger, and are displayed as plain text in the profile. No new retention policy or storage format is introduced.

The profile uses the existing local API and performs no remote calls. Data returned by the server is assigned through DOM text nodes rather than interpreted as HTML.
