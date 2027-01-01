# Changelog

## 0.3.0 — One-click update foundation
- Added GitHub Releases update-source configuration and release checking in Settings.
- Added SHA-256-verified package download, SQLite backup, detached Windows update worker, application-file rollback, and automatic restart.
- Added GitHub Actions release packaging workflow for `v*.*.*` tags.
- Persisted Bionic base URL in `local-config.json` (environment variable remains highest priority).
- Persisted preferred model in SQLite.
- Kept user data, local config, and updater backups outside application replacement.

## 0.2.0
- Added SQLite persistence, SSE chat streaming, system telemetry, agent policy profiles, Tailscale-aware launcher, and tests.
