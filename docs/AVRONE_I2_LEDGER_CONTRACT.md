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

## Supported event types

Research task creation, source capture, claim proposal/verification, report
publication, sandbox run lifecycle, and policy decisions.

## Run

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_avrone_i2_intelligence.py' -v
```
