# Oscar — the Joule Thief

Oscar is a portable, zero-dependency Python resource ledger and admission controller. It measures and allocates authorized spare capacity: free CI minutes, sandbox runtime, API calls, bandwidth, storage and explicitly donated compute.

## Ethos and hard limits
- Capture unused capacity; do not steal accounts, credentials, compute, bandwidth or quota.
- Use provider-approved free tiers, public offers, explicitly donated machines and APIs whose terms permit the intended use.
- Never evade rate limits, create fake accounts, rotate identities to defeat quotas, scrape secrets, mine on unsuspecting devices, or use machines without consent.
- Hard $0 ceiling. No card, paid trial, automatic upgrade, paid fallback or overage. If uncertain, disable the pool.
- Measure before scheduling. Reserve before work. Record actual use afterward. Release unused reservations.
- Providers are replaceable. Oscar's core does not depend on any forge.

## Run
Requires Python 3.10+ and only the standard library.

    python3 oscar/oscar.py add-pool --provider demo-free --resource api_calls --capacity 1000 --unit calls --source "official quota URL"
    python3 oscar/oscar.py reserve --pool POOL_ID --amount 50 --task "CI job"
    python3 oscar/oscar.py settle --reservation RESERVATION_ID --action consume
    python3 oscar/oscar.py report
    python3 -m unittest discover -s oscar -p 'test_*.py'

Capacity is illustrative, not a claim about current provider quotas. Register pools only after checking official terms and actual account quota. OSCAR_DB selects persistent SQLite storage.

## Resource types
compute_seconds, sandbox_minutes, api_calls, bandwidth_bytes and storage_bytes. Each pool tracks capacity, used, reserved, available, utilization, period, reset time, verification time and evidence source. Admission refuses work that would exceed the cap.

## Current limits
This MVP is a local ledger and hard-stop admission controller, not yet a provider quota scraper, distributed scheduler, cloud account creator or bandwidth relay. It does not automatically call external AI APIs or launch sandboxes. Those integrations require official APIs, explicit account authorization and provider-specific limits. The JSON report is designed for a later dashboard.

## Portability
The same program and tests run on Linux, macOS, Windows and CI runners with Python. GitHub Actions, GitLab CI and Forgejo Actions can execute the same command. No GitHub-specific API is required by Oscar's core.
