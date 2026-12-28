# Trademark, Naming and Third-Party Compliance

Purpose: keep Crow OS, AVRONE and connected components distinct from third-party products, preserve lawful interoperability, and make release provenance reviewable. This policy is an engineering control, not a legal opinion or a guarantee that all rights questions have been resolved.

## Our product identity

Use these names consistently in product UI, documentation, package metadata and marketing:

- Crow
- Crow OS
- AVRONE
- Great Scale
- CycleKernal
- CONTROL12
- Crow Sovereign Agent Platform

Use original product descriptions, icons, artwork, interface layouts, prompts and instructional text. Do not reproduce a third-party product's distinctive interface, logo, character/avatar design or marketing language merely because an integration is compatible with that product.

## Third-party marks and factual compatibility references

Third-party marks may appear where needed to accurately identify an API, protocol, model or optional connector. A factual compatibility reference is not product branding and must not imply affiliation, sponsorship or endorsement.

| Mark or identifier | Where it may appear | Rule |
|---|---|---|
| Grok / xAI | Optional model-provider metadata, API documentation, historical integration references | Identify the actual upstream service factually. Do not use the mark in Crow or AVRONE product names, logos, taglines, package identities or product positioning. |
| Ollama | Local model-server configuration and documentation | Factual reference to the local server or API. Do not imply endorsement. |
| OpenAI-compatible | Provider protocol documentation and connector configuration | Describe the API shape, not an affiliation with OpenAI or any other vendor. |
| Vercel, GitHub / Actions, Cursor, OpenAI, OpenRouter, Anthropic, Google and other providers | Connector manifests, deployment references and operational documentation | Use only where necessary to identify the actual service; verify current terms and official product naming before public release. |
| Trinity, Sovereign, Ghostshell | Internal components and project codenames | Do not use as third-party brand references or imply another entity's ownership. Conduct a separate trademark search before a public brand launch. |

Use neutral names such as `model-provider`, `agent-network`, `research-connector`, `speech-provider` and `observability-stack` for our own products and packages. Keep provider IDs and model identifiers in configuration manifests, not in the product's core identity.

## Provider integration requirements

Every provider or external connector must have a reviewed manifest that records:

1. Neutral internal ID and accurate factual display name.
2. Protocol and supported capabilities.
3. Official endpoint or local endpoint scope.
4. Credential variable name or secret-store reference; never a credential value.
5. Data sent to the provider, purpose, retention/processing questions and privacy review.
6. Permission scope, allowed destinations and whether the connector is enabled by default.
7. Current official API terms, model terms and relevant SDK/dependency licenses.
8. Maintainer, source of implementation and evidence used to validate compatibility.

A protocol-compatible API is an interoperability contract; it does not mean the providers have identical models, rights, data handling, or capabilities. External calls must be explicit and governed by the operator's privacy and routing settings. Never hard-code a cloud provider as a required runtime dependency when an operator-configured alternative exists.

The canonical AVRONE provider catalog is maintained in `avrone-daemon/avrone/provider_catalog.json`. Other interfaces should consume the governed contract instead of maintaining divergent vendor lists.

## Copyright, licensing and provenance

- Public visibility of a repository does not itself grant permission to copy or redistribute its code.
- Do not copy or adapt third-party source code unless a valid license or explicit permission allows that use. Record the upstream source, version/commit, license, changes and required attribution.
- Preserve copyright, license and notice files for dependencies and vendored components where their terms require it.
- Review model weights and datasets separately from the code that calls them; model availability does not imply unrestricted commercial use or redistribution rights.
- Inventory fonts, icons, photographs, UI assets, templates, prompts and documentation separately. Prefer original assets or assets with documented redistribution rights.
- Confirm contributor ownership and provenance for internal code moved between repositories. An internal repository copy is not automatically clear of third-party restrictions.
- Do not claim legal clearance when the license is missing, ambiguous or unreviewed. Escalate unresolved ownership or license questions before distribution.

## Release evidence

Every distributable release should include:

- `THIRD_PARTY_NOTICES.md` with the upstream component, purpose, version and applicable notice.
- An SBOM covering direct and transitive application dependencies and container images.
- License evidence for bundled code, fonts, icons, images, model weights and datasets.
- Provider/API terms review and a record of which external services are optional.
- A branding scan for product names, logos and marketing copy.
- Provenance for imported or adapted source.

A missing license, unknown source, or unclear model/data term is an unresolved finding—not permission. CI can catch known forbidden branding patterns and missing manifest fields, but cannot determine ownership or replace a legal review.
