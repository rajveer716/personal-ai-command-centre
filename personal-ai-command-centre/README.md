# Personal AI Command Centre — version 0.3.0

A private, phone-first PWA for your HP OmniBook and Bionic local AI server. This build preserves the existing OpenAI-compatible Bionic endpoint and adds durable chat storage, streaming, telemetry extensions, and configurable agent permission profiles.

## What changed in 0.3.0

- **One-click update framework:** configure a public GitHub repository once, check releases from Settings, verify release ZIP SHA-256, create a SQLite backup, stage the app, and restart. The update worker keeps `data/`, `local-config.json`, and `.updates/` outside the replacement.
- **Rollback support:** the updater snapshots application files and restores them if file installation fails.
- **Bionic configuration persistence:** `local-config.json` stores the Bionic API base URL and embedding model ID; the environment variable `BIONIC_BASE_URL` still takes precedence. The preferred Qwen model ID is migrated as the default preference and future model selections are saved in SQLite.
- **Release automation:** `.github/workflows/release.yml` packages version tags and publishes a ZIP plus SHA256SUMS.txt.

## What changed in 0.2

- **SQLite persistence:** dashboard password hash, conversations, messages, and agent permission profiles are stored in `data/command-centre.sqlite3`. Passwords are PBKDF2-HMAC-SHA256 hashed with a random salt; the plaintext password is not stored.
- **Streaming AI Studio:** token chunks stream from Bionic through the dashboard; stop generation; persistent conversation list; open and delete saved conversations.
- **System monitor:** RAM plus optional CPU telemetry when `psutil` is installed; request/token counters. GPU, NPU, temperature and per-process GPU telemetry are not claimed.
- **Advanced agent policies:** per-agent `observe`, `ask`, and `allowlist` modes plus a fixed action allowlist, saved in SQLite. **Agent execution is deliberately disabled in 0.2**; policy configuration is not a tool runner.
- **Hybrid themes:** existing presets and custom appearance controls retained.
- **Tailscale-aware launcher:** when Tailscale is installed and signed in on the laptop, the launcher binds the dashboard to its Tailscale IPv4 address only. If not detected, it falls back to loopback-only mode.
- **USB fallback:** the existing ADB reverse helper remains available.

## Requirements

- Windows 10/11 laptop; Python 3.9+ (`py -3 --version`). No mandatory third-party Python packages.
- Bionic running on the laptop at `http://127.0.0.1:1235/v1` (override with `BIONIC_BASE_URL` if needed).
- For remote phone access: Tailscale installed and signed in on both laptop and Vivo phone, using the same tailnet/account or an approved shared device.
- Optional CPU telemetry: `py -3 -m pip install psutil`.

## One-click update setup (one time)

1. Extract the project folder, install Git for Windows and GitHub CLI (`gh`), then sign in once with `gh auth login`.
2. From this project folder, run `SETUP-UPDATE-CHANNEL.ps1` in PowerShell. It creates a public repository named `personal-ai-command-centre`, pushes the source, and tags the initial `v0.3.0` release. Runtime data, SQLite, and local Bionic configuration are excluded from Git.
3. Wait for the GitHub Actions release workflow to publish the ZIP and `SHA256SUMS.txt`.
4. In the dashboard, open Settings → One-click updates and enter the repository name printed by the script (`owner/repository`), then choose **Save update source**.
5. Future releases: choose **Check for updates**, then **Install update**. The installer verifies SHA-256, backs up SQLite, keeps persistent data/config outside the update, installs files, and restarts the dashboard.

The updater currently supports Windows installations and public GitHub Releases. It deliberately does not run arbitrary update scripts from release packages. A failed file-copy attempts to restore the previous application files; the SQLite backup is retained under `.updates/backups/`.

## Install / upgrade safely

1. If you already have a v0.2 installation, stop its dashboard and extract this ZIP into the **same parent folder**, allowing application files to be replaced. The release ZIP deliberately omits `data/` and `local-config.json`, so your SQLite database and local Bionic endpoint configuration remain in place. If you are starting fresh, extract into a new folder.
2. Keep Bionic running.
3. On the laptop, install/sign in to Tailscale. Check the laptop's Tailscale IP in the Tailscale app or run `tailscale ip -4` in PowerShell.
4. Double-click `run-dashboard.bat`. On first launch, create a password of at least 8 characters. It is stored as a salted PBKDF2 hash in the local SQLite database, so it survives server restarts.
5. If Windows Firewall blocks the connection, right-click `allow-tailscale-firewall.bat` and choose **Run as administrator**. This adds an inbound TCP 8765 rule only for Tailscale CGNAT addresses (`100.64.0.0/10`).
6. Install/open Tailscale on the Vivo and connect it to the same tailnet. In phone Chrome, visit `http://<LAPTOP-TAILSCALE-IP>:8765` (for example `http://100.x.y.z:8765`).
7. Log in with the password created at first launch. In Chrome, choose **Install app** / **Add to Home screen**.

### USB fallback

If you prefer USB, stop the dashboard, set `COMMAND_CENTRE_HOST=127.0.0.1` in the terminal before starting `server.py`, run `connect-phone-usb.bat`, and open `http://127.0.0.1:8765` on the phone. The Tailscale launcher already falls back to loopback if Tailscale is not detected.

## Bionic compatibility

The dashboard continues to proxy to `BIONIC_BASE_URL`, defaulting to `http://127.0.0.1:1235/v1`. Model discovery uses `/models`; chat uses `/chat/completions` with OpenAI-compatible SSE streaming enabled. Your Bionic model ID and embedding model are not hard-coded. Keep the Bionic reasoning budget configured as you previously set it if you want to avoid reasoning-only responses.

If Bionic rejects streaming requests, check whether its OpenAI-compatible server supports `stream: true`. Version 0.3.0 currently expects SSE streaming for chat; non-streaming fallback is not implemented yet.

## Tailscale security model

- The dashboard binds to the laptop's Tailscale IPv4 address only when `tailscale ip -4` succeeds; otherwise it binds to `127.0.0.1`. It does not bind to `0.0.0.0`.
- Bionic remains on laptop loopback (`127.0.0.1:1235`) and is never exposed to the tailnet directly.
- Tailscale carries the connection over its encrypted WireGuard-based tailnet. The dashboard login remains required.
- Do not create router port forwards or expose port 1235.
- The firewall helper is optional and must be run elevated only if Windows blocks the connection. It scopes remote addresses to the Tailscale CGNAT range.
- Session cookies are HttpOnly and SameSite=Strict; sessions expire after 12 hours and are held in server memory. Restarting the server logs clients out.

## Database and backups

The database is `data/command-centre.sqlite3`. Back it up with the server stopped by copying the `data` folder. It contains your conversation history, agent policy configuration, and password hash. Do not share it. Do not delete it to reset the password, because that would also delete your saved conversations. A dedicated password-reset utility is planned.

## Tests

From the project folder, run:

```powershell
py -3 -m unittest discover -s tests -v
py -3 -m py_compile server.py
```

The integration tests start a local fake OpenAI-compatible Bionic endpoint and verify login, model discovery, streaming, SQLite conversation persistence, agent-policy validation, updater repository validation, preferred-model persistence, archive path validation, and authentication gates. They do not test your installed Bionic build, Vivo browser, Tailscale account, or Windows Firewall.

## Current limitations / next milestones

- One-click updates need a public GitHub repository and at least one published release; no repository was configured in this package.
- Knowledge Vault / RAG document ingestion is still planned; no document contents are indexed in 0.2.
- Agent profiles and permissions are configurable, but no agents execute tools yet.
- GPU/NPU, temperature, per-process memory, tokens-per-second, and model load/unload controls are not implemented.
- Chat uses SSE; if the client disconnects mid-generation, the incomplete turn may not be saved.
- Tailscale and firewall behavior must be verified on your own laptop/phone; this build has not been end-to-end tested on your devices.

## Troubleshooting

- **Could not reach Bionic:** confirm `http://127.0.0.1:1235/v1/models` works on the laptop.
- **No model answer:** check Bionic's reasoning/output budget settings and model ID.
- **Phone cannot connect:** verify Tailscale is connected on both devices; confirm the IP with `tailscale ip -4`; if needed run the firewall helper as administrator.
- **Port in use:** close the old dashboard process or set `COMMAND_CENTRE_PORT` to another port in the launcher.
- **Old UI remains on phone:** close the installed PWA completely, reload the page, or clear the site's cached data; the service-worker cache was versioned for 0.2.
