# Crow OS AVRONE-I2 ledger contract

`crow_os.intelligence.append_intelligence_event` is the v1 adapter between
AVRONE-I2 services and the existing Crow OS ledger.

## Invariants

- Validate the complete envelope before writing.
- Reject unknown fields and unknown event types.
- Require a timezone-aware timestamp and bounded JSON payload.
- v1 accepts only public/internal data classifications.
- Preserve the existing ledger sequence, hash-chain and signature verification.
- No event envelope grants capabilities; authorization remains the Broker's job.

## Signed ledger setup

The adapter does not create or manage keys. Callers must construct the ledger
with an operator-provisioned signer when signed entries are required. Tests use
a test-only HMAC key. Production key custody remains outside the repository.

## Public checkpoint verification

The kernel ledger uses HMAC; independent verification of those signatures
requires the shared secret. An operator can instead export a snapshot after
checking every HMAC and sign the snapshot with a separately provisioned Ed25519
private key:

```bash
PYTHONPATH=src python tools/ledger_checkpoint.py export \
  --home /path/to/crow-home --private-key /secure/operator-key.pem > checkpoint.json
PYTHONPATH=src python tools/ledger_checkpoint.py verify \
  --public-key /trusted/operator-public-key.pem < checkpoint.json
```

Keys must be PEM-encoded Ed25519 keys, provisioned and trusted out of band.
Both commands require the `cryptography` package (`pip install -e ".[test]"`).
The verifier needs neither private key nor broker secret. A valid checkpoint
authenticates the snapshot and its hash chain as a statement by that operator;
it does not independently verify the original HMAC signatures, establish that
the signer is authorized, prove that all real-world actions were logged, or
detect later truncation without a previously trusted checkpoint. Checkpoints
contain the complete ledger and may contain sensitive data. Use a protected
destination and share only with authorized recipients. Development homes use
path-derived HMAC keys and are not production evidence.

## Supported event types

Research task creation, source capture, claim proposal/verification, report
publication, sandbox run lifecycle, and policy decisions.

## Run

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_avrone_i2_intelligence.py' -v
```
