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
