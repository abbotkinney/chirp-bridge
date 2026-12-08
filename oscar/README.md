# Oscar — the Joule Thief

Oscar is a portable Python resource ledger and admission controller. It measures and allocates authorized spare capacity: free CI minutes, sandbox runtime, API calls, bandwidth, storage and explicitly donated compute.

## Ethos and hard limits
- Capture unused capacity; do not steal accounts, credentials, compute, bandwidth or quota.
- Use provider-approved free tiers, public offers, explicitly donated machines and APIs whose terms permit the intended use.
- Never evade rate limits, create fake accounts, rotate identities to defeat quotas, scrape secrets, mine on unsuspecting devices, or use machines without consent.
- Hard $0 ceiling. No card, paid trial, automatic upgrade, paid fallback or overage. If uncertain, disable the pool.
- Measure before scheduling. Reserve before work. Record actual use afterward. Release unused reservations.
- Providers are replaceable. Oscar's core does not depend on any forge.

## Run the resource ledger
The ledger requires Python 3.10+ and the standard library.

    python3 oscar/oscar.py add-pool --provider demo-free --resource api_calls --capacity 1000 --unit calls --source "official quota URL"
    python3 oscar/oscar.py reserve --pool POOL_ID --amount 50 --task "CI job"
    python3 oscar/oscar.py settle --reservation RESERVATION_ID --action consume
    python3 oscar/oscar.py report

Capacity is illustrative, not a claim about current provider quotas. Register pools only after checking official terms and actual account quota. OSCAR_DB selects persistent SQLite storage.

## PoP trust foundation
The separate trust module adds Ed25519 signatures, canonical JSON, HLC future-skew admission, durable SQLite records, duplicate-ID rejection, and evidence receipts bound to the exact record hash, expected action, and expected outcome.

Install the optional cryptographic dependency and run the full suite:

    python3 -m pip install -r oscar/requirements-trust.txt
    python3 -m unittest discover -s oscar -p 'test_*.py' -v

This module is local-only: it does not open network listeners, execute remote tasks, or implement distributed consensus. It fails closed on invalid signatures, unknown records, untrusted witness keys, mismatched receipts, future-skewed timestamps, and duplicate records. Private key bytes are exported only for owner-controlled persistence; production deployment still needs OS-backed or encrypted key storage and an explicit recovery process.

## Resource types
compute_seconds, sandbox_minutes, api_calls, bandwidth_bytes and storage_bytes. Each pool tracks capacity, used, reserved, available, utilization, period, reset time, verification time and evidence source. Admission refuses work that would exceed the cap.

## Current limits
This MVP is a local ledger and hard-stop admission controller, not yet a provider quota scraper, distributed scheduler, cloud account creator or bandwidth relay. It does not automatically call external AI APIs or launch sandboxes. The PoP trust module is a local storage and verification primitive, not a distributed peer network. The supplied Rust PoP engine has not yet been added to this repository or wired to this module.

## Portability
The resource ledger remains standard-library-only. The optional trust module requires the open-source `cryptography` package. GitHub Actions, GitLab CI and Forgejo Actions can run the same tests after installing that dependency. No GitHub-specific API is required by Oscar's core.
