<p align="center">
  <img src="assets/hero-banner.png" width="100%" alt="Acerola-Orion — Local Quota Observatory · Token Ledger · Conversation Time-Vault · Event-Driven Exit Guard" />
</p>

<h1 align="center">Acerola-Orion (雅赛劳拉莉昂)</h1>

<p align="center">
  <a href="https://github.com/zanex-dev/acerola-orion/actions/workflows/ci.yml"><img src="https://github.com/zanex-dev/acerola-orion/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/version-v2.5.0-be123c" alt="Version v2.5.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0.0-e11d48.svg" alt="License: PolyForm Noncommercial 1.0.0" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.15%2B%20(0%20deps)-3776AB.svg" alt="Python 3.15+" /></a>
</p>

<p align="center">
  <a href="README.md"><strong>English</strong></a> · <a href="README_ZH.md"><strong>简体中文</strong></a> · <a href="https://github.com/zanex-dev/acerola-orion/blob/6b7585fe975e48d99117c563d914b878a13a30e8/README.md"><strong>📖 Original README</strong></a> · <a href="PROTOCOL.md">Protocol</a> · <a href="AGENTS.md">Architecture & Agent Map</a> · <a href="docs/PLUGIN_ARCHITECTURE.md">Plugin Architecture</a> · <a href="CHANGELOG.md">Changelog</a>
</p>

**How much of my weekly quota is left?** Acerola-Orion shows your remaining Google Antigravity quota on Windows. Run a quick check or open the dashboard to see which days and models used the most tokens.

Deleted a chat by accident? [Take a look in the vault](#vault). If there’s a backup from before you deleted it, you may be able to get it back.

<a id="quick-start"></a>

## Check your remaining quota

On **Windows with Python 3.15 or later**, open the Antigravity desktop app. [Download and extract the source ZIP](https://github.com/zanex-dev/acerola-orion/archive/refs/heads/main.zip) or clone this repository. Open PowerShell in the folder containing `pyproject.toml` and run this command. You can skip package installation and background services for this check.

```powershell
python -B -m acerola_orion status --no-record
```

Look for **Live Quota Buckets** in the report. For example, `75.000%` next to `gemini-5h` means three quarters of that five-hour allowance remain. Check `gemini-weekly` separately for the weekly allowance. The groups shown depend on what your client reports.

- The desktop interface and much of the report are in Chinese. If you see `离线` (offline), check that Antigravity is open and give its local language server time to start. A missing quota reading does not mean you have run out.
- `--no-record` skips this quota snapshot. Displaying backup status can still initialize a local index under `~/.gemini/acerola_orion/`.
- For a visual overview, run `python -m acerola_orion panel` in the same window. The dashboard needs Tkinter and updates local usage records.

## Pick a question

Run just the command you need from the source directory.

| Question | PowerShell command | What to look for |
| --- | --- | --- |
| Which days and models used the most tokens? | `python -m acerola_orion ledger --days 14` | Input, cache reads and output by day and model, plus recent sessions. |
| How long is this conversation? | `python -m acerola_orion radar` | Context size and cache hits. Add `--mode latest` to follow the most recent session. |
| Do local records explain my quota changes? | `python -m acerola_orion audit` | The tool takes a snapshot and compares readings. Estimates need enough matching steps. |
| Can I keep just one chart open? | `python -m acerola_orion panel --zen` | A single metric and trend chart. Closing the window minimizes it to the tray. |

**How accurate are the estimates?** Antigravity reports the remaining percentage. Local logs supply token counts. Orion applies preset prices and multipliers to estimate costs. The radar flags long conversations at 180,000 and 200,000 tokens. The `2x` label and 250-second cache countdown are local estimates. Your provider determines actual charges and cache lifetimes.

<a id="vault"></a>

## Find, export or restore a conversation

**Backups contain conversation text.** The usage ledger indexes counters and session titles. Orion-Vault separately stores conversation databases, summaries, annotations and selected text or SVG files under `~/.gemini/acerola_orion/chat_vault/` by default. It skips standalone image, audio and video files and upload folders. Treat the whole backup directory as private.

1. Run `python -m acerola_orion vault status` to see the backup count and the automatic backup setting.
2. Run `python -m acerola_orion vault list --deleted` to find conversations removed from the client but still in the vault. You can also use `python -m acerola_orion vault search "keyword"`.
3. Select a conversation in the panel’s **Vault** tab and export it to Markdown to check the contents. Choose restore if you want it back in Antigravity. From the terminal, use `python -m acerola_orion vault export ce81582f` or `python -m acerola_orion vault restore ce81582f`, replacing the example prefix with your own. Restore writes to the client’s data directory and stops by default if the conversation database already exists.

**For a first backup**, run `python -m acerola_orion vault sync`. This manually backs up available conversations even when automatic backups are off. Add `--auto-only` to respect the switch.

Automatic backups default to on and need either the [background guard](#guard) or the [companion Stop hook](#companion) to run. Check the backup count before relying on the setting. `python -m acerola_orion vault off` pauses automatic backups and keeps existing copies. Use `python -m acerola_orion vault on` to resume.

<a id="guard"></a>

## Optional Windows background guard

If a language server keeps running after you quit Antigravity, check `python -m acerola_orion guard status`. The guard watches for the main process to exit. It can then terminate leftover language servers after checking user identity, installation folder, process ancestry and local connection details. Minimizing the app to the tray leaves the main process running.

**Before enabling it**, remember that the guard also samples quota and saves conversations when automatic backups are on. You can skip it for occasional quota checks. For regular use, install the command shortcuts below first.

| Action | After installation |
| --- | --- |
| Start or stop now without changing sign-in settings | `orion guard start` or `orion guard stop` |
| Start now and register for future sign-ins | `orion guard install` |
| Check the running process and registration | `orion guard status` |
| Stop and remove the managed startup entry | `orion guard uninstall` |

Startup uses the `AcerolaOrionGuard` Windows scheduled task and `start_guard_silent.vbs` in the data directory. Closing the dashboard leaves the guard running. See `guillotine.log` for its activity.

## Installation, plugins and technical notes

<details>
<summary>Install command shortcuts and configure the dashboard and workspace plugins</summary>

From the source directory, run `python -m pip install -e . --no-deps` in a Python environment you plan to keep. You can then use `orion` or `acerola-orion` in place of `python -m acerola_orion`. The runtime uses the Python standard library and Windows APIs. Installation may download build tools.

- `orion panel --minimized` starts in the tray. `orion shortcut` adds a Start menu shortcut. `orion shortcut --remove` removes it.
- `tasks_board` displays task and handoff notes from `.agents/tasks/`. `eoq_guard` tracks context budgets with per-window controls. [Handoff guide](docs/EOQ_HANDOFF_GUIDE.md)
- `version_vault` manages older workspace files separately. Check `orion archive status --json`, then use `orion archive scan --workspace .` to list candidates for the current project. Preview with `orion archive seal --workspace . --dry-run`. **Confirming an archive moves the originals by default.** To keep the originals, replace `--dry-run` with `--confirm --keep-source`. `orion archive push` can send archives to a configured Git remote. Check the contents and destination first.
- All three plugins are available by default after installation. Set `ACEROLA_ORION_DISABLED_PLUGINS` to a comma-separated list of plugin names, or set `ACEROLA_ORION_DISABLE_PLUGINS=1` to skip plugin discovery. [Plugin interfaces](docs/PLUGIN_ARCHITECTURE.md)

</details>

<a id="companion"></a>

<details>
<summary>Connect Antigravity skills and hooks or share only statistics with an assistant</summary>

Start with `orion companion status`. Running `orion companion install --workspace .` from your project changes your user configuration and workspace to add skills, plugins and hooks. [Review the bundled files](acerola_orion/integrations/antigravity/README.md) first.

- `--no-hooks` skips global hooks. `--no-global-skills` skips global skills and plugins. `--include-rules` adds workspace rules. `--force` overwrites existing managed entries.
- Run `orion companion uninstall --workspace . --remove-workspace --remove-global` from the same folder to remove managed entries.
- For statistics alone, use `orion pulse --json` for a local summary or `orion mcp --read-only` for read-only tools. Both skip plugin discovery and count only ledger records already checkpointed to the main database. [Protocol and fields](PROTOCOL.md)
- `orion vault export-config --output settings.zip --json` exports selected settings and database copies to a new file. Treat this export as sensitive.

</details>

<details>
<summary>Inspect data sources and run tests</summary>

- The [status client](acerola_orion/rpc.py) connects only to `127.0.0.1` using the local language server’s port and CSRF token. No separate Google sign-in is required. [Telemetry](acerola_orion/telemetry.py) also reads local logs for throttling and latency. It does not modify the installed Antigravity package or proxy model traffic.
- The [ledger](acerola_orion/ledger.py) processes `transcript.jsonl` incrementally and falls back to the first eight characters of a conversation ID when the title is missing. The [cache radar](acerola_orion/cache_radar.py) estimates cache state from logs and supports `smart_guard`, `latest` and `pinned` session selection.
- Inspect [conversation backups](acerola_orion/vault.py) and [process cleanup](acerola_orion/guillotine.py) separately. This project is distributed as source code.
- Run `python -B -m unittest discover -s tests -v` in the source directory for the core tests.

</details>

## Optional extras

These three extensions are installed separately from `companion`. Each guide covers permissions, setup and tests.

- [Safety Guard](extras/orion-safety-guard/README.md) lets you review selected commands before execution.
- [Dev Toolkit](extras/orion-dev-toolkit/README.md) includes a code outline tool and guides to project structure and version management.
- [Shinobu Bridge](extras/orion-shinobu-bridge/README.md) shares Orion statistics with Shinobu over a local connection.

## Independent project

Acerola-Orion is independently maintained, with no affiliation, sponsorship or endorsement from Google. The software is provided as is under its license and used at your own risk. The author assumes no responsibility for account restrictions arising from third-party sign-in tools, reverse proxies, modified clients or shared or resold accounts.

## License

Except for MIT-exempt materials and third-party materials with their own notices, all other repository files use the [PolyForm Noncommercial License 1.0.0](LICENSE) (`PolyForm-Noncommercial-1.0.0`, Noncommercial Source-Available). Noncommercial use is permitted under its terms; uses outside its Permitted Purpose require prior written authorization from zanex-dev.

Public protocol specifications (`*PROTOCOL*.md`) are licensed under [MIT](https://spdx.org/licenses/MIT.html); retain the copyright and permission notice when copying or redistributing the specification, templates, or substantial portions thereof. Copyright (c) 2026 zanex-dev.

`Required Notice: Copyright (c) 2026 zanex-dev (https://github.com/zanex-dev) | Source: https://github.com/zanex-dev/acerola-orion. Licensed under PolyForm Noncommercial License 1.0.0. For PolyForm Noncommercial License 1.0.0 materials only, uses outside its Permitted Purpose require prior written authorization from zanex-dev. MIT materials in Dual-License Scope are excluded.`

**Contributions**: Issues and discussions are welcome; without a prior written contributor license agreement granting `zanex-dev` commercial dual-licensing rights, external code pull requests are not merged and external copyrightable patches or contributions submitted via Issues, Discussions, or other channels are not incorporated (factual feedback may be independently re-implemented).
