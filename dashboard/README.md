# Oscar Console v1

Static, mobile-first, read-only dashboard for Oscar's resource ledger.

## Preview locally

1. Export a minimized snapshot from the machine that owns the Oscar SQLite database:
   `python3 oscar/oscar.py export-status --output dashboard/status.json`
2. Serve the repository root with any static file server and open `dashboard/`, or open the HTML in a browser and use **Choose status.json**.
3. The file picker reads the snapshot locally; it does not upload the file.

## Privacy and security

The export aggregates by resource type, unit and period. It deliberately omits provider names, pool IDs, task names, notes, evidence URLs, database paths and credentials. The dashboard validates the schema and zero-dollar policy before rendering. No external JavaScript, analytics, cookies or third-party assets are used.

## Independent hosting

The GitLab Pages job in `.gitlab-ci.yml` publishes this static dashboard. It generates an empty snapshot during CI because a GitLab runner does not have access to an operator's local SQLite database. That empty snapshot is not live telemetry. To use a private site, enable GitLab Pages access control for the project and restrict access to project members in GitLab settings. Hosting is not considered private until that setting is verified.

## Current limits

This is a monitor, not a login system, live backend, scheduler, webhook receiver or remote-control panel. A Pages access gate protects the static site; it does not create operator roles inside the dashboard. Live status publishing and operator actions are later milestones and must use an authenticated backend with server-side secrets.