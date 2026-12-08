# Phonecian Platform Observatory v1

## Purpose

A read-only, evidence-first inventory for the whole Phonecian platform: source control, CI builds, deployments, hosts, node runtimes, transports, peers, and verified transfers. This is deliberately wider than Oscar's resource-capacity console.

**Operating rule:** a configured integration is not a live service; a successful build is not an installed app; a published static site is not a backend; a DNS name is not a dedicated IP; a transport test is not a connected peer.

## Evidence states

Every inventory item has exactly one state:

- `verified_live`: a timestamped observation from the system that owns the resource, or a signed node heartbeat/receipt verified against a trusted identity.
- `deployed_unverified`: provider reports a successful deployment, but no application-level health/heartbeat has been observed.
- `configured_only`: code/configuration exists; no successful live observation.
- `not_present`: explicitly checked and confirmed absent in the named scope.
- `unknown`: not checked, not observable, or evidence is missing. Never convert unknown to zero or offline.

A record must include `observed_at`, `evidence_source`, and a stable `record_id`. If the source cannot establish a field, its value is null and its status is unknown.

## Inventory layers

1. **Code:** repository, branch, commit, PR.
2. **Build:** workflow run, conclusion, artifact name, digest, expiry.
3. **Deployment:** provider, service ID, deployment ID, domain, branch/commit, deploy state.
4. **Host/network:** provider, host label, public IP, private IP, DNS name, port, network overlay. IP fields are optional and only populated from provider/node evidence. Do not resolve a CDN hostname and label an edge IP as a dedicated server IP.
5. **Runtime:** process/service identity, version, health endpoint, last heartbeat, uptime.
6. **Transport/peer:** route type (LAN, Tailscale, direct WebRTC, TURN, store-and-forward), peer identity, handshake result, latency, last successful exchange.
7. **Proof:** signed message digest, receiver verification, signed receipt digest, timestamp, transfer bytes.
8. **Cost/resources:** billing plan, known monthly/usage cost, budget ceiling, CPU, memory, storage. Unknown cost is blocked under the $0 rule.

## Privacy and safety

- This dashboard is local-file-only in v1. It does not phone home, scan networks, resolve hosts, collect IPs, or expose a public API.
- Raw IPs and hostnames can identify a device or location. Keep imported snapshots on the operator's device; share redacted exports only.
- Never put provider tokens, private keys, bearer tokens, recovery phrases, or secret URLs in a snapshot.
- Node heartbeat ingestion in a later phase must authenticate the node signature, enforce freshness/replay protection, and accept only explicitly enrolled identities.
- No public listener, TURN relay, VPS, paid API, or new cloud resource is created by this change.
- $0 spending ceiling remains enforced. Unknown or metered costs are not eligible.

## Snapshot format

The browser accepts JSON with `schema_version: 1` and an `inventory` array. Example (illustrative only; not a statement of live infrastructure):

```json
{
  "schema_version": 1,
  "snapshot_id": "operator-generated-uuid",
  "generated_at": "2026-12-08T00:00:00Z",
  "policy": { "budget_ceiling_usd": 0 },
  "inventory": [
    {
      "record_id": "render-static-prod",
      "layer": "deployment",
      "name": "Example static site",
      "state": "deployed_unverified",
      "provider": "Render",
      "service_id": "provider-service-id",
      "domain": "example.onrender.com",
      "public_ip": null,
      "private_ip": null,
      "branch": "main",
      "commit": "full-commit-sha",
      "observed_at": "2026-12-08T00:00:00Z",
      "evidence_source": "provider deployment API",
      "notes": "Static hosting only; no backend implied."
    }
  ]
}
```

The dashboard treats absent fields as unknown. It does not infer a host IP from a domain.

## Repeatable operational goal: One node. One connection. One proof.

A run passes only when all steps have evidence:

1. Two independently running, enrolled nodes emit fresh signed heartbeats.
2. Node A challenges Node B; B proves possession of its enrolled key.
3. A sends a 1 KiB signed test message.
4. B verifies signature, freshness, authorization, and digest.
5. B returns a signed receipt containing the message digest.
6. A verifies the receipt and records actual route, round-trip latency, timestamps, and receipt digest.
7. Observatory shows both nodes, the verified route, and the proof. If any step fails, show the exact failed step; do not mark the network live.

Repeat this same test after a node restart, network change, app update, or transport change. Do not add more transports until this passes.

## Current verified baseline (2026-12-08)

This section is a dated inventory snapshot; refresh it from provider APIs before relying on it.

- GitHub repository: `abbotkinney/chirp-bridge` (private; source code exists).
- Render static site `chirp-bridge-v1`: service `srv-dcbmhgt9el5s7394r880`, domain `https://chirp-bridge-v1.onrender.com`, latest observed deployment `dep-dcc0hdgae00c73bhhhi0` reported live. This proves a static deployment, not a Phonecian node or backend.
- Render preview static site `chirp-bridge-preview`: service `srv-dcbiir0n74is7391p90g`, domain `https://chirp-bridge-preview.onrender.com`, latest observed deployment `dep-dcbin7gm7kps73adjlm0` reported live. This proves a preview static deployment only.
- GitHub Actions Genesis recovery APK build: run `48082361203` succeeded and uploaded artifact `phonecian-oscar-genesis-debug-apk`. This proves a build artifact exists, not that it is installed or running on a phone.
- Dedicated origin IPs: unknown. The Render static sites are managed hosting; no dedicated origin IP was confirmed.
- Oracle VPS, backend API, database service, public Oscar daemon, IPFS daemon/provider connection, WebRTC peer, TURN relay, and live node heartbeat: unknown / not verified live in the last inventory inspection.
- Render metrics queries returned no samples for the requested interval. This is missing telemetry, not proof of zero visitors.

## Implementation phases

- **v1 (this branch):** offline/local JSON import, evidence states, deployment/node/peer inventory view, IP fields when evidenced, zero-cost guardrail, explicit stale/unknown labels.
- **v1.1:** signed heartbeat envelope and local verifier; no network listener.
- **v1.2:** two-node challenge/message/receipt test using an already-authorized transport.
- **v1.3:** authenticated collector only after operator approves its host, endpoint, access policy, and budget. No browser-held provider credentials.
