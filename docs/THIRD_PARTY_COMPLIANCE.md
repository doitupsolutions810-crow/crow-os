# Crow OS third-party compliance release checklist

This checklist supplements [TRADEMARK_AND_NAMING.md](TRADEMARK_AND_NAMING.md). It does not grant rights, make legal determinations, or replace review of the actual distribution contents.

## Before enabling a provider
- [ ] Verify the official API endpoint and current service terms.
- [ ] Document the connector ID, factual provider name, protocol, supported functions and credential reference.
- [ ] Record what user content, memory, files or telemetry leaves the local environment.
- [ ] Make external providers optional and respect operator consent, data policy and routing configuration.
- [ ] Do not bundle provider logos, proprietary prompts or distinctive user-interface assets without permission.

## Before shipping a release
- [ ] Confirm the repository's chosen license and contributor/source ownership.
- [ ] Generate an SBOM for application dependencies and container images.
- [ ] Record direct and transitive dependency licenses and required notices.
- [ ] Verify licenses and terms for model weights, datasets, fonts, icons, images and other assets.
- [ ] Include `THIRD_PARTY_NOTICES.md` with versioned component attribution.
- [ ] Search product names, package names, UI copy, metadata and marketing claims for third-party branding.
- [ ] Review copied/adapted code and confirm its source license permits the intended use.
- [ ] Resolve all unknown or incompatible license findings before distribution.

## Current state

This checklist is the release policy. It is not evidence that every Crow OS repository, historical commit, model, binary, asset or transitive dependency has already been inventoried or cleared. Each release must attach its own SBOM and evidence.

## Repository licensing audit snapshot (2026-12-28)

The following related repositories were checked through GitHub repository metadata and root-file lookups:

| Repository | GitHub visibility | GitHub license metadata | Root license / notice files |
|---|---|---|---|
| `crow-os` | Public | None | Not found |
| `avrone-daemon` | Public | None | Not found |
| `Avrone` (legacy mirror) | Public; GitHub does not mark it archived | None | Not found |
| `grok-bot-` (companion agent network) | Public | None | Not found |

The four repositories returned `license: null`; none had a root `LICENSE`, `LICENSE.md`, `LICENSE.txt`, `NOTICE` or `THIRD_PARTY_NOTICES.md` at the checked `main` snapshot. The Avrone README describes a W0/read-only freeze, but GitHub's repository state is not archived; that freeze is a project convention, not an enforced archive state.

This finding does **not** establish that any file is infringing. It means the repositories do not currently provide a general open-source license grant for reuse and redistribution. GitHub's licensing guidance explains that without a license, default copyright law applies; repository visibility and forking do not create general permission to redistribute code or make derivative works.

**Cross-repository release status: BLOCKED / NOT CLEARED** until the rights holder confirms ownership or permission for all contributions and chooses the appropriate license(s), and until each repository's dependency, asset, model and source-provenance inventory is complete. Do not copy code from one of these repositories into another on the assumption that public visibility is a license.

The active daemon's Python dependencies are version ranges rather than a resolved lockfile; its Dockerfile uses a mutable `python:3.12-slim` tag and unpinned apt packages. No reproducible SBOM was found in the daemon repository tree. These are additional supply-chain release gates, separate from product-name cleanup.
