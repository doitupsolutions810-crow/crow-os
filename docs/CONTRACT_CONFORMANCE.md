# Cross-runtime contract conformance

Crow OS owns the language-neutral schemas in `schemas/`. The conformance vectors in
`schemas/conformance/` are canonical input examples for each runtime adapter.

## Asset reference v1

- Schema: `schemas/asset-reference-v1.schema.json`
- Shared vectors: `schemas/conformance/asset-reference-v1.json`
- Crow OS validator: `crow_os.contracts.validate_asset_reference`

Downstream adapters should vendor the vector file without editing its cases, run
all entries in `valid` through their validator as accepted references, and run
all entries in `invalid` as rejected references. Adapters may add local storage
checks, but must not silently weaken the wire-contract rules.

The validator checks metadata only. It never resolves `storage_uri`, reads an
arbitrary path, authenticates a caller, or verifies binary content. Those checks
belong to the asset-owning service at the point of access.

The current timestamp implementation accepts RFC 3339 date-times with seconds,
optional fractional seconds, and an explicit UTC marker or numeric offset. Leap
second values are intentionally not accepted until a shared leap-second policy
and test vectors are agreed across all runtimes.
