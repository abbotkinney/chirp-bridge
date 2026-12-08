# Chirp V1: foreign webspace, mirrors, and webhook autonomy

Status: architecture and operator checklist. No external hosting account, webhook, or mirror is assumed to exist until it is configured and tested.

## Non-negotiable operating rules

- Budget ceiling is exactly $0. Do not add a card, enable billing, accept a paid trial, or create a resource that can incur charges.
- No automatic paid fallback. If a free quota is exhausted, pause that integration and keep the local/offline core usable.
- Treat every external host as replaceable. Git remains the source of truth; hosting is a deploy target, not the only copy.
- Keep secrets in provider secret stores, never in Git, build logs, URLs, or webhook payloads.
- One-way publication from the approved primary branch. Mirrors must not automatically write changes back to the primary repository.
- A webhook is a notification, not proof of authorization. Verify signatures, timestamps, repository identity, branch/ref, and delivery ID before acting.

## Provider shortlist

| Provider | Origin / role | $0 capability worth testing | Important limitation / decision |
|---|---|---|---|
| Codeberg Pages | German non-profit forge; static webspace | Free static pages, deployed from a `pages` branch by a git-pages webhook or Forgejo Actions | Repository pages require a public repository. Best independent European static mirror if the published PWA can be public. Not a Rust API host. |
| GitLab Pages | GitLab-hosted forge; static webspace and CI | Pages are available on the Free tier; custom domains and TLS are supported | Static only. Use GitLab as a private source mirror if desired; publish only intentionally public site assets. Check current CI minute limits before relying on pipelines. |
| Tencent EdgeOne Makers | China-based vendor; global CDN and edge/serverless webspace | Free edition advertises static hosting, CI/CD, edge/cloud functions and storage | Free edition quotas and commercialization terms can change. Test account eligibility, region/data handling, and hard-stop behavior before production use. Treat as optional secondary edge host, not the source of truth. |
| Existing Render static site | Existing project preview | Static site can remain a no-cost preview target | It cannot run the Rust API. Do not create paid services or disks. Confirm its branch is explicitly set to the intended release branch before relying on it. |
| Northflank Sandbox | Managed containers / jobs | Free sandbox advertises two services, two jobs and one database | Requires a valid payment method. Excluded under the no-card rule, despite the free label. |
| Fly.io / Railway trials | Container hosting | Trial or promotional credits | Not a permanent no-card $0 foundation. Excluded from autonomous production use. |

### Recommended webspace layout

1. **Primary source:** current private GitHub repository until a second forge is actually connected.
2. **Independent source mirror:** GitLab (private mirror) or another forge the owner can access. Keep this a one-way mirror.
3. **Public static mirror:** Codeberg Pages only if the PWA bundle and repository are deliberately public. Otherwise use GitLab Pages with access controls, or EdgeOne Makers after its terms and quotas are verified.
4. **API/runtime:** do not pretend static Pages can host the Rust daemon. Keep local/self-hosted Rust as the durable runtime. Evaluate a free serverless/edge endpoint only for small webhook intake, not as the authoritative blob store.
5. **Data:** maintain exportable Git history and encrypted backups outside the hosting provider. A static mirror is not a backup of SQLite state or uploaded blobs.

## Webhook design

### Provider adapters

- **GitLab:** prefer its signing-token mode. Verify the Standard Webhooks-style `webhook-id`, `webhook-timestamp`, and HMAC-SHA256 `webhook-signature` over `id.timestamp.raw_body`. Reject stale timestamps and compare signatures in constant time.
- **Forgejo / Gitea / Codeberg:** use the raw-body HMAC-SHA256 signature header (`X-Gitea-Signature` / compatible `X-Hub-Signature-256`), delivery UUID, and event header. Never trust a secret copied into a JSON payload.
- **GitHub:** use `X-Hub-Signature-256` and `X-GitHub-Delivery`; process only explicitly allowed event types.

Normalize accepted events to an internal envelope:

```json
{
  "provider": "gitlab|forgejo|github",
  "repository": "canonical-owner/repository",
  "event": "push",
  "ref": "refs/heads/main",
  "commit": "full-commit-sha",
  "delivery_id": "provider-delivery-uuid",
  "received_at": "RFC3339 timestamp"
}
```

### Safe processing pipeline

1. Read and retain the exact raw request bytes only long enough to verify the signature.
2. Enforce a small request-body limit; reject malformed JSON, unknown repositories, unapproved refs, and unsupported event types.
3. Verify signature and timestamp; use constant-time comparison.
4. Deduplicate by `provider + delivery_id` in persistent storage.
5. Acknowledge only after the event is safely recorded. Do not run long builds inside the webhook request.
6. Dispatch an allowlisted job: mirror sync, validation, or static publish. Never execute shell commands or arbitrary URLs supplied by the payload.
7. Retry transient failures with bounded exponential backoff; keep a dead-letter record after the retry budget.
8. Run scheduled reconciliation even when webhooks work. This catches missed deliveries and disabled hooks.
9. Report status to the project dashboard without exposing tokens or payload secrets.

## Autonomy levels

- **Level 0 — current:** GitHub Actions validates builds and smoke tests.
- **Level 1 — next:** scheduled + push-triggered one-way mirror to configured GitLab and Codeberg repositories. It safely skips any provider whose URL/credentials are not configured.
- **Level 2:** signed inbound webhooks normalize events and enqueue jobs; scheduled reconciliation remains the fallback.
- **Level 3:** publish the static PWA to two independent webspaces; health checks compare release commit IDs and automatically mark a failed target as degraded, never switching to a paid service.
- **Level 4:** remote daemon-to-daemon exchange over separately hosted machines, with authenticated peer identities and transport-specific tests. The current two-instance CI test is not this milestone.

## Required owner setup before external mirroring

For each mirror, create an empty destination repository and provide its HTTPS clone URL plus a narrowly scoped write token through the repository's Actions secrets:

- `GITLAB_MIRROR_URL`, `GITLAB_MIRROR_USERNAME`, `GITLAB_MIRROR_TOKEN`
- `CODEBERG_MIRROR_URL`, `CODEBERG_MIRROR_USERNAME`, `CODEBERG_MIRROR_TOKEN`

Do not paste tokens into chat or commit them. The automation must remain inert when a provider's secrets are absent. Use a dedicated mirror branch/repository and confirm its initial history before enabling scheduled pushes.

## Source links checked 2026-12-07

- Codeberg Pages and git-pages webhook publishing: https://docs.codeberg.org/codeberg-pages/
- Codeberg Pages custom-domain authorization: https://docs.codeberg.org/codeberg-pages/using-custom-domain/
- GitLab Pages Free-tier availability and static-only behavior: https://docs.gitlab.com/user/project/pages/
- GitLab webhook signing and replay protection: https://docs.gitlab.com/user/project/integrations/webhooks/
- Forgejo webhook signatures, delivery IDs, and branch filters: https://forgejo.org/docs/latest/user/repository/webhooks/
- Tencent EdgeOne Makers Free pricing: https://pages.edgeone.ai/pricing
- Tencent EdgeOne Makers quota limits: https://pages.edgeone.ai/document/limits-and-quotas
- Northflank Sandbox pricing and payment-method requirement: https://northflank.com/pricing and https://northflank.com/docs/v1/application/getting-started/create-a-project

This is a shortlist, not a claim that any external account has been connected or any webhook has been delivered successfully.
