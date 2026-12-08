# Oscar Dock v1

Oscar's dock is a portable, Python-standard-library runtime. It is deliberately
small enough to move between a laptop, mini-PC, private server, or other
operator-controlled host. GitHub and GitLab are source mirrors, not Oscar's
home and not runtime dependencies.

## Ethos (hard requirements)

- **$0 ceiling:** no paid fallback, trial-credit dependency, auto-upgrade, or
  hidden overage. The dock does not provision infrastructure or spend money.
- **Permission before power:** it only reads Oscar's existing local SQLite
  ledger. It does not discover quotas by scraping, bypass provider limits,
  or launch jobs.
- **Local-first:** default listener is loopback only. Remote binding is refused
  unless the operator explicitly opts in and places the service behind a
  trusted HTTPS or private-network proxy.
- **Privacy by default:** telemetry excludes provider names, pool IDs, task
  names, notes, and evidence URLs. Request logs omit query strings and headers.
- **Read-only console:** only GET is supported. POST, PUT, and DELETE are
  rejected. Health is public but contains no secret or ledger detail.
- **Portable and inspectable:** Python standard library and SQLite only; no
  vendor SDK, external daemon, telemetry collector, or proprietary service.
- **Fail closed:** a missing/short token prevents startup; missing or damaged
  ledger data produces an API error rather than invented healthy values.
- **No single-forge dependency:** source can be mirrored. Runtime and local
  ledger remain usable without GitHub or GitLab being online.

## Run locally

From the repository root:

```sh
export OSCAR_DOCK_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export OSCAR_DB="$PWD/oscar-data/oscar.sqlite3"
./scripts/run-oscar-dock.sh
```

Open `http://127.0.0.1:8787/`. The console asks for the token. It is kept in
this browser tab's session storage, never in the URL or persistent local
storage. The live endpoint is `GET /api/telemetry` with
`Authorization: Bearer <token>`. `GET /health` is unauthenticated and
contains only process health. The API is read-only.

The dashboard is served by the same process and origin, avoiding wildcard
CORS. Do not expose the default HTTP listener directly to the public internet.

## Private remote access

Prefer a private overlay network or SSH tunnel, leaving the dock bound to
127.0.0.1. If a reverse proxy is used, terminate HTTPS there, restrict access
to trusted clients, and keep the dock port private. Remote binding requires
both a long random token and `OSCAR_DOCK_ALLOW_REMOTE=1`; this switch is not
a substitute for HTTPS, firewalling, or private access control.

## What v1 is — and is not

V1 is a live read-only view of the SQLite ledger on the machine running Oscar.
It is not a cloud scheduler, remote job executor, multi-node consensus system,
or durable cloud database. It does not keep running if its host is off. A
static Render site cannot host this process or its SQLite state. Do not deploy
this to ephemeral hosting and describe it as persistent. Deployment to a
remote host is a separate operator decision after confirming free-tier limits,
privacy, and storage durability.

## Recovery

Back up the SQLite database using SQLite's online backup mechanism or while
Oscar is stopped; include the repository's recovery instructions and keep at
least one copy outside the primary host. Never commit the live database or
bearer token to Git.
