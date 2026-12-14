# AETHRION session journal integrity

This module provides an append-only JSONL event journal with a SHA-256 hash
chain and a read-only audit of session lifecycle events. It also cross-checks
the journal head against a session snapshot before reconstructing recovery
metadata.

## Safety properties

- A missing, truncated, malformed, or tampered journal fails closed.
- Session IDs and attempt lifecycle ordering are checked.
- A running attempt is marked as requiring checkpoint verification.
- Recovery metadata never triggers automatic training resumption.
- Snapshot event count and journal-head hash must match exactly.

## Scope

This change adds the journal implementation and unit tests. It does not grant
dataset approval, mark any human review complete, start training, or release
models. Integration into the family training supervisor is a separate step
and must be validated with the full test suite before being enabled.
