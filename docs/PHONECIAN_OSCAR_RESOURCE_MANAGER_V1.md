# Phonecian Oscar Resource Manager v1

## Purpose

The resource manager ranks resources that have already been explicitly
authorized by a valid signed ResourceGrant. It is an evaluator, not a
scanner, cloud provisioner, account creator, credential broker, or job runner.

## Selection rules

- Only grants addressed to this Oscar identity and signed by a trusted issuer
  are eligible.
- Expired, not-yet-valid, revoked, out-of-scope, exhausted, or unhealthy
  resources are excluded.
- Only free and operator_owned price classes are eligible. Metered and
  unknown-cost resources are excluded; there is no paid fallback.
- Recent health observations rank ahead of unknown or stale health. Healthy
  resources rank ahead of degraded ones; latency breaks ties.
- Health is advisory evidence, not proof of provider honesty or availability.
- No endpoint is contacted during ranking. No credential is resolved. No
  budget is consumed by ranking.

## Mandatory execution boundary

A returned candidate is only a recommendation. Immediately before any real
operation, the caller must invoke ResourceRegistry.authorize with the exact
resource ID, operation, endpoint, data class, and estimated costs. That method
atomically reserves cumulative budget and revalidates the signed grant,
expiry, revocation, and scope. If authorization fails, the operation must not
run.

This separation prevents a stale ranking from becoming permission. A future
provider adapter must independently enforce its fixed endpoint, TLS, request
bounds, no-redirect policy, and credential callback.

## Current limitations

- No automatic internet discovery or probing.
- No cloud VPS provisioning, API signup, billing, or credential storage.
- No cross-node consensus or distributed budget accounting.
- Resource health must be recorded by an explicitly authorized monitor; this
  version does not run probes.
- The registry remains a local SQLite authority. Multi-device synchronization
  requires a later signed replication design with conflict and revocation rules.

## Tests

The test suite covers free-resource preference, health and latency ranking,
stale observations, scope filtering, exhausted budgets, revocation, expiry,
and the invariant that evaluation does not reserve budget.
