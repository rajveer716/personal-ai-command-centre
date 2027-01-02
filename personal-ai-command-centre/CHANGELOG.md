# Changelog

## 0.3.3 — New look and update fixes
- Fixed: starting a new chat failed with "Conversation not found".
- Redesigned the interface: chat box first, memory dial, Graphite, Paper and Moss themes.
- Version number now matches the release, so updates stop being offered again.
- Phone loads new files first and keeps the saved copy only as a fallback.
- Release workflow stops if the tag and app version differ.

## 0.3.0 — One-click update foundation
- Added GitHub Releases update-source configuration and release checking in Settings.
- Added SHA-256-verified package download, SQLite backup, detached Windows update worker, application-file rollback, and automatic restart.
- Added GitHub Actions release packaging workflow for `v*.*.*` tags.
- Persisted Bionic base URL in `local-config.json` (environment variable remains highest priority).
- Persisted preferred model in SQLite.
- Kept user data, local config, and updater backups outside application replacement.

## 0.2.0
- Added SQLite persistence, SSE chat streaming, system telemetry, agent policy profiles, Tailscale-aware launcher, and tests.
