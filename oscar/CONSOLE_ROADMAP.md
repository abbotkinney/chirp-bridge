# Oscar Console — build sequence

## v1 (this change)
- Static mobile-first dashboard.
- Privacy-minimized JSON export from the SQLite ledger.
- Local snapshot import without upload.
- GitLab Pages publishing job, suitable for an independent forge mirror.
- Empty CI snapshot is explicitly not live telemetry.

## v1.1 — after GitLab mirror exists
- Verify private Pages access control in the GitLab project settings.
- Add a documented operator-controlled snapshot publishing workflow.
- Add independent source mirror health checks and visible last-success timestamps.

## v2 — authenticated live status
- Deploy only to a confirmed no-card, no-overage host or owner-operated node.
- Backend API with read-only Observer and narrowly scoped Operator roles.
- Signed status envelopes, replay protection, key rotation and revocation.
- Live node heartbeat and job status ingestion.
- No browser-held provider secrets; no arbitrary shell execution from the dashboard.

## v3 — distributed Oscar
- Provider adapters using official quota APIs only.
- Independent schedulers with bounded retries and idempotent job leases.
- Exportable SQLite state, encrypted backups and tested restore.
- Hard-stop on uncertain quota, unavailable billing state or exhausted free allowance.

Every milestone must preserve a strict $0 ceiling and fail closed.