# Oscar Dock v1 acceptance checklist

- [x] Python standard-library runtime; no new package dependency
- [x] Default loopback-only bind
- [x] Refuse short/missing bearer token
- [x] Public minimal health endpoint
- [x] Authenticated live read-only telemetry
- [x] Telemetry aggregates data and omits provider names, IDs, task names, notes, and evidence URLs
- [x] Reject mutation methods
- [x] Same-origin dashboard serving; no wildcard CORS
- [x] Dashboard keeps token in tab-scoped session storage, not URL or persistent storage
- [x] Local snapshot import remains supported
- [x] Explicit $0-only and no-paid-fallback policy
- [x] Remote bind requires explicit opt-in
- [x] Documentation distinguishes live runtime from static hosting
- [ ] Run automated tests in the repository CI environment
- [ ] Choose and verify an operator-controlled persistent host before calling the dock deployed
- [ ] Configure private access / HTTPS before enabling remote access
- [ ] Test backup and restore on the chosen host

The unchecked items are deliberately not represented as completed. No hosted
service has been created, no secrets have been set, and no data has been moved.
