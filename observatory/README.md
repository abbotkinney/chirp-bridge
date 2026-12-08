# Phonecian Observatory

This folder contains the local-only, evidence-first platform inventory viewer.

## Open it

1. Download this repository branch or open `observatory/index.html` from a local checkout.
2. Open `index.html` in a modern browser.
3. Choose **Load telemetry JSON**.
4. Select `current-snapshot.json`.

The starter snapshot records the last checked baseline. Its timestamps are historical and it does not refresh itself. Re-inspect GitHub and Render before treating it as current.

## What the labels mean

- **deployed_unverified**: hosting provider reported a deployment live; this does not prove an application node or API is healthy.
- **configured_only**: code, repository, or CI configuration exists; not a live runtime.
- **unknown**: no adequate evidence. Unknown is not offline and is not zero.

No IP is guessed from a hostname. No network scan or external request is performed by this page.

## Refreshing the baseline

Create a new JSON snapshot that follows `docs/PHONECIAN_PLATFORM_OBSERVATORY_V1.md`. Update `snapshot_id` and `generated_at`, preserve evidence source and observation time for every record, and leave unavailable IPs null. Do not include tokens, private keys, bearer credentials, or recovery phrases.

The next real network milestone is still: two enrolled nodes, fresh signed heartbeats, a signed test message, and a verified signed receipt over an observed route.
