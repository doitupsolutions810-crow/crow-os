# Crow OS agent visual identity

Crow OS uses an original geometric glyph system for agent identification. The marks are abstract, non-character symbols, rendered with Crow-owned CSS and a separate color palette. They are not designed to reproduce a third-party avatar sheet, character face, logo or distinctive product interface.

## Current glyph and palette contract

Glyph IDs: `orbit`, `lattice`, `prism`, `vector`, `pulse`, `beacon`, `compass`, `helix`, `quartz`, `circuit`, `crest`, `ripple`, `nucleus`.

Color IDs: `frost`, `copper`, `ember`, `amber`, `solar`, `jade`, `aqua`, `cobalt`, `violet`, `rose`, `graphite`.

The same glyph/color pair is used in the agent rail and profile card. No face or eye features are used.

## Legacy profile compatibility

Previously stored avatar values are supported through read-time aliases. Examples include `blob → nucleus`, `round → orbit`, `star → crest`, `orange → amber`, and `blue → cobalt`. The original on-disk agent manifest is not rewritten merely by reading or displaying it. Old API clients can still submit their previous identifiers; the create API normalizes known aliases into the current vocabulary. The v1 JSON Schema accepts both vocabularies so existing v1 records remain valid, while the API returns and creates the new canonical values. Unknown identifiers continue to fail validation.

A future manifest migration, if needed, must be versioned and must preserve existing agent IDs, tool grants, permissions, memory namespaces, threads and audit history.

## Scope

This is an original interface and asset implementation. It does not copy third-party logos, imagery, prompts or proprietary interface files. Factual provider/API names may still appear in connector metadata where needed for accurate interoperability; they are separate from Crow OS product identity.
